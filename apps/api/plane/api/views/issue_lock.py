# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Third party imports
from drf_spectacular.utils import OpenApiResponse, extend_schema

# Module imports
from plane.app.permissions import ProjectEntityPermission
from plane.app.views.issue.lock import LOCK_REQUEST, LOCK_RESPONSE, UNLOCK_REASON_PARAMETER, WorkItemLockMixin
from plane.utils.openapi import PROJECT_ID_PARAMETER, WORKSPACE_SLUG_PARAMETER

from .base import BaseAPIView

DOCS = {"tags": ["Work Item Locks"], "parameters": [WORKSPACE_SLUG_PARAMETER, PROJECT_ID_PARAMETER]}


class WorkItemLockAPIEndpoint(WorkItemLockMixin, BaseAPIView):
    """Work Item Lock Endpoint

    A lock lets one user, typically a service user such as an invoicing system, hold a
    work item: while it is locked only the holder can change it and the work items below
    it of the types the lock covers. Everyone else gets 423 Locked. Comments stay open.
    """

    permission_classes = [ProjectEntityPermission]
    issue_kwarg = "work_item_id"

    @extend_schema(
        operation_id="retrieve_work_item_lock",
        summary="Retrieve the lock of a work item",
        description="The lock that holds the work item: its own, or an ancestor's that covers its type.",
        responses={200: LOCK_RESPONSE, 404: OpenApiResponse(description="The work item is not locked")},
        **DOCS,
    )
    def get(self, request, slug, project_id, work_item_id):
        return self.lock_get(request, slug, project_id)

    @extend_schema(
        operation_id="lock_work_item",
        summary="Lock a work item",
        description=(
            "Lock the work item for the caller. `unlock_users` and `unlock_roles` (`admin`) name who else may "
            "release it; `child_types` lists the work item types below it that the lock covers (null: all). "
            "Locking again updates the caller's own lock."
        ),
        request=LOCK_REQUEST,
        responses={
            200: LOCK_RESPONSE,
            201: LOCK_RESPONSE,
            409: OpenApiResponse(description="Locked by someone else"),
            423: OpenApiResponse(description="Held by a lock of an ancestor"),
        },
        **DOCS,
    )
    def post(self, request, slug, project_id, work_item_id):
        return self.lock_post(request, slug, project_id)

    @extend_schema(
        operation_id="unlock_work_item",
        summary="Unlock a work item",
        description="Release the lock. Allowed for its holder and the users and roles it names. `reason` is recorded.",
        responses={204: None, 403: OpenApiResponse(description="Not allowed to unlock")},
        tags=DOCS["tags"],
        parameters=[*DOCS["parameters"], UNLOCK_REASON_PARAMETER],
    )
    def delete(self, request, slug, project_id, work_item_id):
        return self.lock_delete(request, slug, project_id)
