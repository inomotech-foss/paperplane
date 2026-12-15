# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Acknowledgement and quiz blocks, for people in the app.

Taking a quiz and confirming live here only: these views authenticate by
session cookie alone, and page_quiz.record_attempt refuses token-authenticated
requests and bots on top of that. API v1 reads results and manages keys, and
offers no way to confirm for a person.
"""

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.response import Response

from plane.app.permissions import ProjectPagePermission
from plane.app.serializers.page_quiz import (
    PageQuizAttemptRequestSerializer,
    PageQuizAttemptSerializer,
    PageQuizKeyStateSerializer,
    PageQuizKeyUpdateSerializer,
    PageQuizStateSerializer,
    PageQuizStatusRowSerializer,
    key_state,
)
from plane.app.views.page.approval import project_page, refused
from plane.utils import page_quiz
from plane.utils.openapi import CURSOR_PARAMETER, PER_PAGE_PARAMETER
from plane.utils.openapi.pagination import paginated_response
from plane.utils.page_quiz import QuizError

from ..base import BaseAPIView

QUIZ_ERROR = OpenApiResponse(description="Refused: see error_code")
BLOCK_ID_PARAMETER = OpenApiParameter(
    name="block_id",
    description="The data-id of the quiz-block-component",
    type=OpenApiTypes.STR,
    location=OpenApiParameter.PATH,
)
HISTORY_PARAMETER = OpenApiParameter(
    name="history",
    description="Also return every earlier revision of the settings",
    type=OpenApiTypes.BOOL,
    location=OpenApiParameter.QUERY,
    required=False,
)


def page_not_found():
    return Response({"error": "Page not found"}, status=status.HTTP_404_NOT_FOUND)


def block_not_found():
    return refused(
        QuizError(
            "NOT_A_QUIZ_BLOCK",
            "The page has no acknowledgement or quiz block with this id",
            status.HTTP_404_NOT_FOUND,
        )
    )


def quiz_state(request, page, project_id, block_id):
    """PageQuizStateSerializer data for the current user, or None when the page has no such block."""
    current = page_quiz.target(page, project_id)
    # attempts go to the version in force with approvals on, else to the body as it is now
    in_version = page_quiz.find_block(current.html if current.approvals else page.description_html, block_id)
    block = in_version or page_quiz.find_block(page.description_html, block_id)
    if block is None:
        return None
    key = page_quiz.current_key(page.id, block.id)
    refusal = page_quiz.take_refusal(request, page, project_id)
    if refusal is None and current.approvals and current.version is None:
        refusal = QuizError("VERSION_NOT_IN_FORCE", "")
    elif refusal is None and in_version is None:
        refusal = QuizError("NOT_A_QUIZ_BLOCK", "")
    elif refusal is None and page_quiz.key_complete(in_version, key) is False:
        refusal = QuizError("KEY_INCOMPLETE", "")
    manager = page_quiz.is_manager(request.user.id, page, project_id)
    rows = page_quiz.status_rows(page, project_id, block.id, only_user_id=request.user.id)
    mine = page_quiz.attempts_visible_to(request.user, page, project_id, block.id).filter(user_id=request.user.id)
    data = {
        "block_id": block.id,
        "kind": block.kind,
        "question_count": block.total,
        "pass_mark": block.required_score if block.kind == page_quiz.PageQuizAttempt.QUIZ else None,
        "in_version": in_version is not None,
        "version_id": current.version.id if current.version else None,
        "in_force_kind": current.in_force_kind,
        "revision": current.revision,
        "can_take": refusal is None,
        "take_blocked_reason": refusal.code if refusal else None,
        "can_manage": manager,
        "key_complete": page_quiz.key_complete(block, key) if manager else None,
        "my_status": rows[0] if rows else None,
        "my_last_attempt": mine.select_related("key").first(),
    }
    return PageQuizStateSerializer(data).data


class PageQuizEndpoint(BaseAPIView):
    """Where the current user stands with one block, and what they may do."""

    permission_classes = [ProjectPagePermission]

    @extend_schema(parameters=[BLOCK_ID_PARAMETER], responses={200: PageQuizStateSerializer, 404: QUIZ_ERROR})
    def get(self, request, slug, project_id, page_id, block_id):
        page = project_page(slug, project_id, page_id, request.user)
        if page is None:
            return page_not_found()
        data = quiz_state(request, page, project_id, block_id)
        if data is None:
            return block_not_found()
        return Response(data, status=status.HTTP_200_OK)


class PageQuizAttemptsEndpoint(BaseAPIView):
    permission_classes = [ProjectPagePermission]

    @extend_schema(
        parameters=[BLOCK_ID_PARAMETER, CURSOR_PARAMETER, PER_PAGE_PARAMETER],
        responses={200: paginated_response(PageQuizAttemptSerializer)},
    )
    def get(self, request, slug, project_id, page_id, block_id):
        """Attempts on the block, newest first: everyone's for a quiz manager, otherwise the user's own."""
        page = project_page(slug, project_id, page_id, request.user)
        if page is None:
            return page_not_found()
        return self.paginate(
            request=request,
            queryset=page_quiz.attempts_visible_to(request.user, page, project_id, block_id).select_related("key"),
            on_results=lambda attempts: PageQuizAttemptSerializer(attempts, many=True).data,
            default_per_page=50,
        )

    @extend_schema(
        parameters=[BLOCK_ID_PARAMETER],
        request=PageQuizAttemptRequestSerializer,
        responses={
            201: PageQuizAttemptSerializer,
            400: QUIZ_ERROR,
            403: QUIZ_ERROR,
            404: QUIZ_ERROR,
            409: QUIZ_ERROR,
        },
    )
    def post(self, request, slug, project_id, page_id, block_id):
        """Confirm, or answer the quiz. The server marks it and returns the score and the questions answered wrong."""
        page = project_page(slug, project_id, page_id, request.user)
        if page is None:
            return page_not_found()
        serializer = PageQuizAttemptRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            attempt = page_quiz.record_attempt(
                request,
                page,
                project_id,
                block_id,
                answers=serializer.validated_data["answers"],
                version_id=serializer.validated_data["version_id"],
            )
        except QuizError as error:
            return refused(error)
        return Response(PageQuizAttemptSerializer(attempt).data, status=status.HTTP_201_CREATED)


class PageQuizStatusEndpoint(BaseAPIView):
    """Every expected person's status for the block. Quiz managers only."""

    permission_classes = [ProjectPagePermission]

    @extend_schema(
        parameters=[BLOCK_ID_PARAMETER], responses={200: PageQuizStatusRowSerializer(many=True), 403: QUIZ_ERROR}
    )
    def get(self, request, slug, project_id, page_id, block_id):
        page = project_page(slug, project_id, page_id, request.user)
        if page is None:
            return page_not_found()
        try:
            page_quiz.require_manager(request.user.id, page, project_id)
        except QuizError as error:
            return refused(error)
        rows = page_quiz.status_rows(page, project_id, block_id)
        return Response(PageQuizStatusRowSerializer(rows, many=True).data, status=status.HTTP_200_OK)


class PageQuizKeyEndpoint(BaseAPIView):
    """The block's settings: answer key and expected people. Quiz managers only; never part of the page."""

    permission_classes = [ProjectPagePermission]

    @extend_schema(
        parameters=[BLOCK_ID_PARAMETER, HISTORY_PARAMETER], responses={200: PageQuizKeyStateSerializer, 403: QUIZ_ERROR}
    )
    def get(self, request, slug, project_id, page_id, block_id):
        page = project_page(slug, project_id, page_id, request.user)
        if page is None:
            return page_not_found()
        try:
            page_quiz.require_manager(request.user.id, page, project_id)
        except QuizError as error:
            return refused(error)
        history = request.query_params.get("history") == "true"
        return Response(key_state(page, project_id, block_id, history=history), status=status.HTTP_200_OK)

    @extend_schema(
        parameters=[BLOCK_ID_PARAMETER],
        request=PageQuizKeyUpdateSerializer,
        responses={200: PageQuizKeyStateSerializer, 400: QUIZ_ERROR, 403: QUIZ_ERROR},
    )
    def put(self, request, slug, project_id, page_id, block_id):
        """Save a new revision of the settings. Fields left out keep their value."""
        page = project_page(slug, project_id, page_id, request.user)
        if page is None:
            return page_not_found()
        serializer = PageQuizKeyUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            page_quiz.set_key(
                page,
                project_id,
                request.user,
                block_id,
                answers=serializer.validated_data.get("answers"),
                expected_users=serializer.validated_data.get("expected_users"),
            )
        except QuizError as error:
            return refused(error)
        return Response(key_state(page, project_id, block_id), status=status.HTTP_200_OK)
