# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Third party imports
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema, inline_serializer
from rest_framework import serializers, status
from rest_framework.response import Response

# Module imports
from plane.app.permissions import ProjectEntityPermission
from plane.db.models import Issue, IssueLock, IssueLockRoleChoices
from plane.utils.issue_lock import (
    LockConflict,
    acquire_lock,
    can_unlock,
    lock_covering,
    release_lock,
    serialize_lock,
)

from .. import BaseAPIView

LOCK_REQUEST = inline_serializer(
    name="WorkItemLockSettings",
    fields={
        "reason": serializers.CharField(required=False, allow_blank=True, max_length=255),
        "unlock_users": serializers.ListField(child=serializers.UUIDField(), required=False),
        "unlock_roles": serializers.ListField(
            child=serializers.ChoiceField(choices=IssueLockRoleChoices.choices), required=False
        ),
        "child_types": serializers.ListField(child=serializers.UUIDField(), required=False, allow_null=True),
    },
)

LOCK_RESPONSE = inline_serializer(
    name="WorkItemLock",
    fields={
        "issue_id": serializers.UUIDField(),
        "locked_by": serializers.UUIDField(),
        "locked_by_name": serializers.CharField(),
        "locked_at": serializers.DateTimeField(),
        "reason": serializers.CharField(),
        "unlock_users": serializers.ListField(child=serializers.UUIDField()),
        "unlock_roles": serializers.ListField(child=serializers.CharField()),
        "child_types": serializers.ListField(child=serializers.UUIDField(), allow_null=True),
        "can_edit": serializers.BooleanField(),
        "can_unlock": serializers.BooleanField(),
    },
)

UNLOCK_REASON_PARAMETER = OpenApiParameter(
    name="reason",
    type=str,
    location=OpenApiParameter.QUERY,
    required=False,
    description="Why the lock is released; recorded in the activity",
)


class WorkItemLockMixin:
    """GET / POST / DELETE of the lock of one work item, shared by the app and the public API.

    GET returns the lock that holds the work item (its own, or one of an ancestor that
    covers it) or 404. POST locks it for the caller: `reason`, `unlock_users` (user ids),
    `unlock_roles` (`admin`) and `child_types` (the work item types below it the lock
    covers; null for all). POSTing again updates the caller's own lock. DELETE releases
    it, for its holder and whoever the lock names; an optional `reason` is recorded.
    """

    issue_kwarg = "issue_id"

    def get_issue(self, slug, project_id):
        return Issue.issue_objects.get(pk=self.kwargs[self.issue_kwarg], project_id=project_id, workspace__slug=slug)

    def lock_get(self, request, slug, project_id):
        issue = self.get_issue(slug, project_id)
        lock = lock_covering(issue.id)
        if lock is None:
            return Response({"error": "The work item is not locked"}, status=status.HTTP_404_NOT_FOUND)
        return Response(serialize_lock(lock, request.user), status=status.HTTP_200_OK)

    def lock_post(self, request, slug, project_id):
        issue = self.get_issue(slug, project_id)
        try:
            lock, created = acquire_lock(issue, request.user, request.data)
        except LockConflict as conflict:
            return Response(
                {"error": "The work item is already locked", "lock": serialize_lock(conflict.lock, request.user)},
                status=status.HTTP_409_CONFLICT,
            )
        return Response(
            serialize_lock(lock, request.user),
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )

    def lock_delete(self, request, slug, project_id):
        issue = self.get_issue(slug, project_id)
        lock = IssueLock.objects.filter(issue=issue).select_related("locked_by", "issue").first()
        if lock is None:
            return Response({"error": "The work item is not locked"}, status=status.HTTP_404_NOT_FOUND)
        if not can_unlock(lock, request.user):
            return Response(
                {"error": "Only the holder of the lock and the users and roles it names can unlock it"},
                status=status.HTTP_403_FORBIDDEN,
            )
        reason = request.query_params.get("reason") or (
            request.data.get("reason") if isinstance(request.data, dict) else ""
        )
        release_lock(lock, request.user, reason[:255] if isinstance(reason, str) else "")
        return Response(status=status.HTTP_204_NO_CONTENT)


class IssueLockEndpoint(WorkItemLockMixin, BaseAPIView):
    permission_classes = [ProjectEntityPermission]

    @extend_schema(operation_id="get_issue_lock", responses={200: LOCK_RESPONSE, 404: OpenApiResponse()})
    def get(self, request, slug, project_id, issue_id):
        return self.lock_get(request, slug, project_id)

    @extend_schema(
        operation_id="lock_issue",
        request=LOCK_REQUEST,
        responses={200: LOCK_RESPONSE, 201: LOCK_RESPONSE, 409: OpenApiResponse()},
    )
    def post(self, request, slug, project_id, issue_id):
        return self.lock_post(request, slug, project_id)

    @extend_schema(
        operation_id="unlock_issue",
        parameters=[UNLOCK_REASON_PARAMETER],
        responses={204: None, 403: OpenApiResponse()},
    )
    def delete(self, request, slug, project_id, issue_id):
        return self.lock_delete(request, slug, project_id)
