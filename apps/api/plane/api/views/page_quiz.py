# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Acknowledgement and quiz blocks over API v1: read results, manage answer keys.

API keys and OAuth tokens act for a person but are not that person reading
the page, so there is deliberately no way to confirm or take a quiz here.
People do that in the app (plane.app.views.page.quiz), which takes session
cookies only.
"""

import uuid
from datetime import datetime, time

from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiRequest, OpenApiResponse
from rest_framework import status
from rest_framework.response import Response

from plane.app.permissions import ProjectEntityPermission, ProjectPagePermission
from plane.app.serializers.page_quiz import (
    PageQuizAttemptSerializer,
    PageQuizBlockSerializer,
    PageQuizKeyStateSerializer,
    PageQuizKeyUpdateSerializer,
    PageQuizStatusRowSerializer,
    key_state,
)
from plane.app.views.page.approval import project_page, refused
from plane.utils import page_quiz
from plane.utils.openapi import (
    CURSOR_PARAMETER,
    INVALID_REQUEST_RESPONSE,
    PER_PAGE_PARAMETER,
    create_paginated_response,
    page_docs,
)
from plane.utils.page_quiz import QuizError

from .base import BaseAPIView

QUIZ_ERROR = OpenApiResponse(description="Refused: see error_code")
MANAGERS = "Quiz managers only: the page owner (owned_by), project admins and page approvers."


def _query(name, description, type=OpenApiTypes.STR):
    return OpenApiParameter(name=name, description=description, type=type, location=OpenApiParameter.QUERY)


BLOCK_ID_PARAMETER = OpenApiParameter(
    name="block_id",
    description="The data-id of the quiz-block-component",
    type=OpenApiTypes.STR,
    location=OpenApiParameter.PATH,
)

PAGINATED_ATTEMPTS = create_paginated_response(
    PageQuizAttemptSerializer,
    "PaginatedPageQuizAttemptResponse",
    "Paginated quiz attempts and confirmations",
    "Paginated Page Quiz Attempts",
)


def _moment(value):
    """An ISO 8601 time, or a date meaning its start; naive values are in the server's time zone."""
    try:
        moment = parse_datetime(value)
        if moment is None:
            day = parse_date(value)
            moment = datetime.combine(day, time.min) if day else None
    except ValueError:
        return None
    if moment is not None and timezone.is_naive(moment):
        moment = timezone.make_aware(moment)
    return moment


def page_not_found():
    return Response({"error": "Page not found"}, status=status.HTTP_404_NOT_FOUND)


class PageQuizListAPIEndpoint(BaseAPIView):
    permission_classes = [ProjectPagePermission]

    @page_docs(
        operation_id="list_page_quizzes",
        summary="List acknowledgement and quiz blocks",
        description=(
            "The page's acknowledgement and quiz blocks as readers see them: from the version in force when the "
            "project has page approvals, else from the page body. A block without questions is an acknowledgement. "
            "Whether the key is complete and how many people are current, outdated or missing are given to quiz "
            "managers only (the page owner, project admins and page approvers)."
        ),
        responses={200: OpenApiResponse(description="Blocks", response=PageQuizBlockSerializer(many=True))},
    )
    def get(self, request, slug, project_id, page_id):
        """List acknowledgement and quiz blocks"""
        page = project_page(slug, project_id, page_id, request.user)
        if page is None:
            return page_not_found()
        blocks = page_quiz.blocks_summary(page, project_id, request.user)
        return Response(PageQuizBlockSerializer(blocks, many=True).data, status=status.HTTP_200_OK)


class PageQuizAttemptsAPIEndpoint(BaseAPIView):
    permission_classes = [ProjectPagePermission]

    @page_docs(
        operation_id="list_page_quiz_attempts",
        summary="List attempts on a block",
        description=(
            "Confirmations and quiz attempts on one block, newest first: everyone's for a quiz manager, otherwise "
            "the caller's own. Each names the page version it was made on, its score and the questions answered "
            "wrong, never the right options."
        ),
        parameters=[BLOCK_ID_PARAMETER, CURSOR_PARAMETER, PER_PAGE_PARAMETER],
        responses={200: PAGINATED_ATTEMPTS},
    )
    def get(self, request, slug, project_id, page_id, block_id):
        """List attempts on a block"""
        page = project_page(slug, project_id, page_id, request.user)
        if page is None:
            return page_not_found()
        return self.paginate(
            request=request,
            queryset=page_quiz.attempts_visible_to(request.user, page, project_id, block_id).select_related("key"),
            on_results=lambda attempts: PageQuizAttemptSerializer(attempts, many=True).data,
        )


class PageQuizStatusAPIEndpoint(BaseAPIView):
    permission_classes = [ProjectPagePermission]

    @page_docs(
        operation_id="retrieve_page_quiz_status",
        summary="Who has confirmed or passed a block",
        description=(
            "One row per expected person: current (confirmed or passed on the version in force, or on a revision "
            "the approver marked editorial since), outdated (on an earlier version) or missing, with the number of "
            "attempts, the best score and the date of the first pass. Expected people are the block's "
            "expected_users, or every project member and admin. " + MANAGERS
        ),
        parameters=[BLOCK_ID_PARAMETER],
        responses={200: OpenApiResponse(description="Status", response=PageQuizStatusRowSerializer(many=True))},
    )
    def get(self, request, slug, project_id, page_id, block_id):
        """Who has confirmed or passed a block"""
        page = project_page(slug, project_id, page_id, request.user)
        if page is None:
            return page_not_found()
        try:
            page_quiz.require_manager(request.user.id, page, project_id)
        except QuizError as error:
            return refused(error)
        rows = page_quiz.status_rows(page, project_id, block_id)
        return Response(PageQuizStatusRowSerializer(rows, many=True).data, status=status.HTTP_200_OK)


class PageQuizKeyAPIEndpoint(BaseAPIView):
    permission_classes = [ProjectPagePermission]

    @page_docs(
        operation_id="retrieve_page_quiz_key",
        summary="Retrieve a block's answer key and expected people",
        description=(
            "The current settings revision of a block, and whether the key covers every question of the version "
            "attempts go to and of the draft. history=true adds every revision. " + MANAGERS
        ),
        parameters=[BLOCK_ID_PARAMETER, _query("history", "Also return every earlier revision", OpenApiTypes.BOOL)],
        responses={200: OpenApiResponse(description="Settings", response=PageQuizKeyStateSerializer)},
    )
    def get(self, request, slug, project_id, page_id, block_id):
        """Retrieve a block's answer key and expected people"""
        page = project_page(slug, project_id, page_id, request.user)
        if page is None:
            return page_not_found()
        try:
            page_quiz.require_manager(request.user.id, page, project_id)
        except QuizError as error:
            return refused(error)
        history = request.query_params.get("history") == "true"
        return Response(key_state(page, project_id, block_id, history=history), status=status.HTTP_200_OK)

    @page_docs(
        operation_id="set_page_quiz_key",
        summary="Set a block's answer key and expected people",
        description=(
            "Save a new settings revision. answers maps each question's data-id to the data-id of its right option; "
            "expected_users lists who must confirm or pass (empty: every project member and admin). A field left "
            "out keeps its value. The key is not page content: changing it needs no new approval, and it never "
            "appears in the page, its versions or its PDF. " + MANAGERS
        ),
        parameters=[BLOCK_ID_PARAMETER],
        request=OpenApiRequest(request=PageQuizKeyUpdateSerializer),
        responses={
            200: OpenApiResponse(description="Saved", response=PageQuizKeyStateSerializer),
            400: QUIZ_ERROR,
        },
    )
    def patch(self, request, slug, project_id, page_id, block_id):
        """Set a block's answer key and expected people"""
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


class ProjectQuizAttemptsAPIEndpoint(BaseAPIView):
    """Every confirmation and quiz attempt in a project, for training records."""

    permission_classes = [ProjectEntityPermission]

    @page_docs(
        operation_id="list_project_quiz_attempts",
        summary="List quiz attempts in a project",
        description=(
            "Confirmations and quiz attempts on the project's pages, newest first. Project admins and page approvers "
            "see every attempt, a page's owner the attempts on that page, everyone their own."
        ),
        parameters=[
            _query("since", "Only attempts made at or after this time (ISO 8601)", OpenApiTypes.DATETIME),
            _query("page_id", "Only attempts on this page", OpenApiTypes.UUID),
            _query("user_id", "Only attempts by this user", OpenApiTypes.UUID),
            _query("block_id", "Only attempts on blocks with this data-id"),
            CURSOR_PARAMETER,
            PER_PAGE_PARAMETER,
        ],
        responses={200: PAGINATED_ATTEMPTS, 400: INVALID_REQUEST_RESPONSE},
    )
    def get(self, request, slug, project_id):
        """List quiz attempts in a project"""
        attempts = page_quiz.project_feed(request.user, slug, project_id)
        since = request.query_params.get("since")
        if since:
            moment = _moment(since)
            if moment is None:
                return Response({"error": "since must be an ISO 8601 date or time"}, status=status.HTTP_400_BAD_REQUEST)
            attempts = attempts.filter(created_at__gte=moment)
        if request.query_params.get("block_id"):
            attempts = attempts.filter(block_id=request.query_params["block_id"])
        for parameter in ("page_id", "user_id"):
            value = request.query_params.get(parameter)
            if value:
                try:
                    attempts = attempts.filter(**{parameter: uuid.UUID(value)})
                except ValueError:
                    return Response({"error": f"{parameter} must be a UUID"}, status=status.HTTP_400_BAD_REQUEST)
        return self.paginate(
            request=request,
            queryset=attempts.select_related("key"),
            on_results=lambda rows: PageQuizAttemptSerializer(rows, many=True).data,
        )
