# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Python imports
import json

# Django imports
from django.db import transaction
from django.db.models import Q

# Third party imports
from rest_framework import status
from rest_framework.response import Response
from drf_spectacular.utils import OpenApiResponse, OpenApiRequest

# Module imports
from plane.api.serializers import PageSerializer, PageSnapshotSerializer
from plane.app.permissions import ProjectEntityPermission, ProjectPagePermission
from plane.bgtasks.page_transaction_task import page_transaction
from plane.bgtasks.page_version_task import track_page_version
from plane.db.models import Page, Project, ProjectPage
from plane.utils import page_metadata
from plane.utils.page_control import (
    PageControlError,
    copy_page,
    frozen_error,
    managed_changes,
    managed_error,
    may_write_locked,
    queue_copy_tasks,
    readable_page,
    snapshot_name,
)
from plane.utils.live_content import notify_live_content_replaced
from plane.utils.page_order import PagePlacementError, move_page, next_sort_order, placement_error_response
from .base import BaseAPIView
from plane.utils.openapi import (
    page_docs,
    CURSOR_PARAMETER,
    PER_PAGE_PARAMETER,
    FIELDS_PARAMETER,
    EXPAND_PARAMETER,
    create_paginated_response,
    INVALID_REQUEST_RESPONSE,
    EXTERNAL_ID_EXISTS_RESPONSE,
)


class PageListCreateAPIEndpoint(BaseAPIView):
    """Page List and Create Endpoint"""

    serializer_class = PageSerializer
    model = Page
    permission_classes = [ProjectEntityPermission]
    use_read_replica = True

    def get_queryset(self):
        return (
            Page.objects.filter(workspace__slug=self.kwargs.get("slug"))
            .filter(
                projects__id=self.kwargs.get("project_id"),
                project_pages__deleted_at__isnull=True,
            )
            .filter(
                projects__project_projectmember__member=self.request.user,
                projects__project_projectmember__is_active=True,
            )
            .filter(projects__archived_at__isnull=True)
            .filter(Q(owned_by=self.request.user) | Q(access=Page.PUBLIC_ACCESS))
            .select_related("workspace")
            .select_related("owned_by")
            .distinct()
        )

    @page_docs(
        operation_id="create_page",
        summary="Create page",
        description="Create a new page in a project with the given name and HTML description.",
        request=OpenApiRequest(request=PageSerializer),
        responses={
            201: OpenApiResponse(
                description="Page created",
                response=PageSerializer,
            ),
            400: INVALID_REQUEST_RESPONSE,
            409: EXTERNAL_ID_EXISTS_RESPONSE,
        },
    )
    def post(self, request, slug, project_id):
        """Create page

        Create a new page in a project with the given name and HTML description.
        Supports external ID tracking for integration purposes.
        """
        project = Project.objects.get(pk=project_id, workspace__slug=slug)

        if (
            request.data.get("external_id")
            and request.data.get("external_source")
            and Page.objects.filter(
                workspace__slug=slug,
                projects__id=project_id,
                external_source=request.data.get("external_source"),
                external_id=request.data.get("external_id"),
            ).exists()
        ):
            page = Page.objects.filter(
                workspace__slug=slug,
                projects__id=project_id,
                external_source=request.data.get("external_source"),
                external_id=request.data.get("external_id"),
            ).first()
            return Response(
                {
                    "error": "Page with the same external id and external source already exists",
                    "id": str(page.id),
                },
                status=status.HTTP_409_CONFLICT,
            )

        serializer = PageSerializer(data=request.data)
        if serializer.is_valid():
            parent = serializer.validated_data.get("parent")
            if parent and not Page.objects.filter(pk=parent.id, workspace__slug=slug, projects__id=project_id).exists():
                return Response(
                    {"error": "Parent page does not exist in the project"},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            try:
                control = managed_changes(None, request.user, serializer.validated_data.pop("managed", False))
            except PageControlError as error:
                return Response(error.payload(), status=status.HTTP_400_BAD_REQUEST)

            page = serializer.save(
                workspace_id=project.workspace_id,
                owned_by_id=request.user.id,
                sort_order=next_sort_order(project_id, parent.id if parent else None),
                **control,
            )
            # Link the page to the project
            ProjectPage.objects.create(
                workspace_id=project.workspace_id,
                project_id=project_id,
                page_id=page.id,
                created_by_id=page.created_by_id,
                updated_by_id=page.updated_by_id,
            )
            # the same index and mention tracking a page created in the app gets
            page_transaction.delay(
                new_description_html=page.description_html,
                old_description_html=None,
                page_id=str(page.id),
                actor_id=str(request.user.id),
            )
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    @page_docs(
        operation_id="list_pages",
        summary="List pages",
        description="Retrieve all pages in a project.",
        parameters=[
            CURSOR_PARAMETER,
            PER_PAGE_PARAMETER,
            FIELDS_PARAMETER,
            EXPAND_PARAMETER,
        ],
        responses={
            200: create_paginated_response(
                PageSerializer,
                "PaginatedPageResponse",
                "Paginated list of pages",
                "Paginated Pages",
            ),
        },
    )
    def get(self, request, slug, project_id):
        """List pages

        Retrieve all pages in a project.
        Returns paginated results.
        """
        return self.paginate(
            request=request,
            queryset=(self.get_queryset().order_by("-created_at")),
            on_results=lambda pages: PageSerializer(pages, many=True, fields=self.fields, expand=self.expand).data,
        )


class PageDetailAPIEndpoint(BaseAPIView):
    """Page Detail Endpoint"""

    serializer_class = PageSerializer
    model = Page
    permission_classes = [ProjectEntityPermission]
    use_read_replica = True

    def get_queryset(self):
        return (
            Page.objects.filter(workspace__slug=self.kwargs.get("slug"))
            .filter(
                projects__id=self.kwargs.get("project_id"),
                project_pages__deleted_at__isnull=True,
            )
            .filter(
                projects__project_projectmember__member=self.request.user,
                projects__project_projectmember__is_active=True,
            )
            .filter(projects__archived_at__isnull=True)
            .filter(Q(owned_by=self.request.user) | Q(access=Page.PUBLIC_ACCESS))
            .select_related("workspace")
            .select_related("owned_by")
            .distinct()
        )

    @page_docs(
        operation_id="retrieve_page",
        summary="Retrieve page",
        description="Retrieve details of a specific page.",
        responses={
            200: OpenApiResponse(
                description="Page retrieved",
                response=PageSerializer,
            ),
        },
    )
    def get(self, request, slug, project_id, page_id):
        """Retrieve page

        Retrieve details of a specific page.
        """
        serializer = PageSerializer(
            self.get_queryset().get(pk=page_id),
            fields=self.fields,
            expand=self.expand,
        )
        return Response(serializer.data, status=status.HTTP_200_OK)

    @page_docs(
        operation_id="update_page",
        summary="Update page",
        description="Partially update an existing page's properties like name or HTML description.",
        request=OpenApiRequest(request=PageSerializer),
        responses={
            200: OpenApiResponse(
                description="Page updated",
                response=PageSerializer,
            ),
            400: INVALID_REQUEST_RESPONSE,
            409: EXTERNAL_ID_EXISTS_RESPONSE,
        },
    )
    def patch(self, request, slug, project_id, page_id):
        """Update page

        Partially update an existing page's properties like name or HTML description.
        Validates external ID uniqueness if provided.
        """
        page = self.get_queryset().get(pk=page_id)

        # a lock freezes the content, not the position in the tree; a managed page's bot writes through it
        if page.is_locked and set(request.data) - {"parent"} and not may_write_locked(page, request.user):
            if page.frozen_at is not None:
                return Response(frozen_error().payload(), status=status.HTTP_400_BAD_REQUEST)
            if page.managed_by_id is not None:
                return Response(managed_error().payload(), status=status.HTTP_400_BAD_REQUEST)
            return Response({"error": "Page is locked"}, status=status.HTTP_400_BAD_REQUEST)

        # Only update access if the page owner is the requesting user
        if page.access != request.data.get("access", page.access) and page.owned_by_id != request.user.id:
            return Response(
                {"error": "Access cannot be updated since this page is owned by someone else"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = PageSerializer(page, data=request.data, partial=True)
        if serializer.is_valid():
            # managed decides the lock of a managed page: it is released with managed=false, not unlocked
            managed = serializer.validated_data.pop("managed", None)
            if page.managed_by_id is not None or managed:
                serializer.validated_data.pop("is_locked", None)
            try:
                control = {} if managed is None else managed_changes(page, request.user, managed)
            except PageControlError as error:
                return Response(error.payload(), status=status.HTTP_400_BAD_REQUEST)

            if (
                request.data.get("external_id")
                and (page.external_id != str(request.data.get("external_id")))
                and Page.objects.filter(
                    workspace__slug=slug,
                    projects__id=project_id,
                    external_source=request.data.get("external_source", page.external_source),
                    external_id=request.data.get("external_id"),
                ).exists()
            ):
                return Response(
                    {
                        "error": "Page with the same external id and external source already exists",
                        "id": str(page.id),
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            old_description_html = page.description_html
            old_metadata = dict(page.metadata or {})
            new_description_html = serializer.validated_data.get("description_html", old_description_html)
            content_changed = new_description_html != old_description_html
            # The editor loads description_binary in preference to the HTML, and the
            # live server saves it back over the HTML. A new body therefore drops the
            # stale binary and JSON, and live rebuilds them from the HTML, as it does
            # for imported pages.
            derived = {"description_binary": None, "description_json": {}} if content_changed else {}

            try:
                with transaction.atomic():
                    if "parent" in serializer.validated_data:
                        parent = serializer.validated_data.pop("parent")
                        parent_id = parent.id if parent else None
                        if parent_id != page.parent_id:
                            # a new parent puts the page at the end of its new siblings
                            serializer.instance, _ = move_page(page.id, project_id, request.user, parent_id)
                    serializer.save(**derived, **control)
                    if content_changed:
                        # an open document would otherwise save its old body over this one
                        notify_live_content_replaced(
                            page=page.id, description_html=serializer.instance.description_html
                        )
            except PagePlacementError as error:
                return Response(placement_error_response(error), status=status.HTTP_400_BAD_REQUEST)

            metadata_changed = not page_metadata.metadata_equal(old_metadata, serializer.instance.metadata)
            if content_changed:
                # the same history and mention tracking an edit in the editor gets
                page_transaction.delay(
                    new_description_html=serializer.instance.description_html,
                    old_description_html=old_description_html,
                    page_id=str(page.id),
                    actor_id=str(request.user.id),
                )
            if content_changed or metadata_changed:
                # owner and classification are content too: a change is a new version
                track_page_version.delay(
                    page_id=str(page.id),
                    existing_instance=json.dumps(
                        {"description_html": old_description_html, "metadata": old_metadata}, default=str
                    ),
                    user_id=str(request.user.id),
                )
            return Response(serializer.data, status=status.HTTP_200_OK)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class PageSnapshotAPIEndpoint(BaseAPIView):
    """Page snapshot endpoint"""

    permission_classes = [ProjectPagePermission]

    @page_docs(
        operation_id="snapshot_page",
        summary="Snapshot page",
        description=(
            "Copy the page as it is now into a new page under it that can never be changed, "
            "e.g. a record as it stood for an audit or a management review. The snapshot keeps the body, "
            "owner and classification, and gets its own copies of the images. Nobody can unlock it."
        ),
        request=OpenApiRequest(request=PageSnapshotSerializer),
        responses={
            201: OpenApiResponse(description="Snapshot created", response=PageSerializer),
            400: INVALID_REQUEST_RESPONSE,
        },
    )
    def post(self, request, slug, project_id, page_id):
        """Snapshot page"""
        page = readable_page(slug, project_id, page_id, request.user)
        if page is None:
            return Response({"error": "Page not found"}, status=status.HTTP_404_NOT_FOUND)
        serializer = PageSnapshotSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        name = serializer.validated_data.get("name") or snapshot_name(page, serializer.validated_data.get("label"))
        with transaction.atomic():
            snapshot = copy_page(page, project_id, request.user, name=name, parent_id=page.id, frozen=True)
        queue_copy_tasks(snapshot, project_id, slug, request.user.id, version=True)
        return Response(PageSerializer(snapshot).data, status=status.HTTP_201_CREATED)
