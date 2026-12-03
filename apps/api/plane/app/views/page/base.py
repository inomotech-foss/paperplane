# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Python imports
import json
from datetime import datetime
from django.core.serializers.json import DjangoJSONEncoder

# Django imports
from django.db import connection, transaction
from django.db.models import (
    Exists,
    OuterRef,
    Q,
    Subquery,
    Value,
    UUIDField,
    Count,
    Case,
    When,
    IntegerField,
)
from django.http import StreamingHttpResponse
from django.contrib.postgres.aggregates import ArrayAgg
from django.contrib.postgres.fields import ArrayField
from django.db.models.functions import Coalesce

# Third party imports
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.response import Response
from drf_spectacular.types import OpenApiTypes

# Module imports
from plane.app.serializers.response.page import (
    PageLiveAccessSerializer,
    PageSummarySerializer,
    PageWithIssuesSerializer,
)
from plane.app.serializers.response.issue import ArchivedAtSerializer
from plane.utils.openapi.serializers import MessageResponseSerializer
from plane.app.permissions import allow_permission, ROLE
from plane.app.serializers import (
    PageSerializer,
    PageDetailSerializer,
    PageBinaryUpdateSerializer,
    PagePositionSerializer,
    PagePositionResponseSerializer,
    PageUpdateSerializer,
)
from plane.app.serializers.favorite import get_favorite_entities
from plane.app.serializers.request.page import TRACK_VISIT_PARAMETER, PageAccessSerializer, PageCreateSerializer
from plane.db.models import (
    Page,
    PageLabel,
    PageLog,
    UserFavorite,
    ProjectMember,
    ProjectPage,
    Project,
    UserRecentVisit,
)
from plane.utils.error_codes import ERROR_CODES
from plane.utils.live_access import notify_live_access_changed
from plane.utils.live_content import GENERATION_HEADER, notify_live_content_replaced, replaced_description
from plane.utils.page_order import PagePlacementError, move_page, next_sort_order, placement_error_response
from plane.utils.order_queryset import PAGE_ORDER_BY_ALLOWLIST, sanitize_order_by

# Local imports
from ..base import BaseAPIView, BaseViewSet
from plane.bgtasks.page_transaction_task import page_transaction
from plane.bgtasks.page_version_task import track_page_version
from plane.bgtasks.recent_visited_task import recent_visited_task
from plane.bgtasks.copy_s3_object import copy_s3_objects_of_description_and_assets
from plane.app.permissions import ProjectPagePermission


def unarchive_archive_page_and_descendants(page_id, archived_at):
    # Your SQL query
    sql = """
    WITH RECURSIVE descendants AS (
        SELECT id FROM pages WHERE id = %s
        UNION
        SELECT pages.id FROM pages, descendants WHERE pages.parent_id = descendants.id
    )
    UPDATE pages SET archived_at = %s WHERE id IN (SELECT id FROM descendants) RETURNING id;
    """

    # Execute the SQL query
    with connection.cursor() as cursor:
        cursor.execute(sql, [page_id, archived_at])
        for (changed_id,) in cursor.fetchall():
            notify_live_access_changed(page=changed_id)


class PageViewSet(BaseViewSet):
    serializer_class = PageSerializer
    model = Page
    permission_classes = [ProjectPagePermission]
    search_fields = ["name"]

    def get_queryset(self):
        subquery = UserFavorite.objects.filter(
            user=self.request.user,
            entity_type="page",
            entity_identifier=OuterRef("pk"),
            workspace__slug=self.kwargs.get("slug"),
        )
        # Membership and the id aggregations are correlated subqueries rather
        # than joins: joining pages x projects x members fans the row set out
        # and forces a DISTINCT plus a GROUP BY over every selected column,
        # which is what made this query melt on large wikis.
        accessible_project_pages = ProjectPage.objects.filter(
            page_id=OuterRef("pk"),
            project__project_projectmember__member=self.request.user,
            project__project_projectmember__is_active=True,
            project__archived_at__isnull=True,
        )
        label_ids_subquery = Subquery(
            PageLabel.objects.filter(page_id=OuterRef("pk"))
            .values("page_id")
            .annotate(arr=ArrayAgg("label_id", distinct=True))
            .values("arr")
        )
        project_ids_subquery = Subquery(
            ProjectPage.objects.filter(page_id=OuterRef("pk"))
            .values("page_id")
            .annotate(arr=ArrayAgg("project_id", distinct=True))
            .values("arr")
        )
        return self.filter_queryset(
            super()
            .get_queryset()
            .filter(workspace__slug=self.kwargs.get("slug"))
            .filter(Exists(accessible_project_pages))
            .filter(Q(owned_by=self.request.user) | Q(access=0))
            .prefetch_related("projects")
            .select_related("workspace")
            .select_related("owned_by")
            .annotate(is_favorite=Exists(subquery))
            .prefetch_related("labels")
            # Sanitize the user-supplied order_by against an allowlist: Django
            # resolves the field at call time, so an unknown field raises
            # FieldError (500 DoS) and a relation path (e.g. owned_by__password)
            # enables ORM relational traversal. Favourites stay
            # pinned first; the sanitized user ordering is the secondary sort
            # (a single .order_by() so it is not overridden), with id as a
            # stable tiebreak for pagination.
            .order_by(
                "-is_favorite",
                sanitize_order_by(
                    self.request.GET.get("order_by", "-created_at"),
                    PAGE_ORDER_BY_ALLOWLIST,
                    default="-created_at",
                ),
                "id",
            )
            .annotate(
                project=Exists(
                    ProjectPage.objects.filter(page_id=OuterRef("id"), project_id=self.kwargs.get("project_id"))
                )
            )
            .annotate(
                label_ids=Coalesce(label_ids_subquery, Value([], output_field=ArrayField(UUIDField()))),
                project_ids=Coalesce(project_ids_subquery, Value([], output_field=ArrayField(UUIDField()))),
            )
            .filter(project=True)
        )

    @extend_schema(request=PageCreateSerializer, responses={201: PageDetailSerializer})
    def create(self, request, slug, project_id):
        description = PageBinaryUpdateSerializer(data=request.data)
        if not description.is_valid():
            return Response(description.errors, status=status.HTTP_400_BAD_REQUEST)
        description_html = description.validated_data.get("description_html", "<p></p>")
        serializer = PageSerializer(
            data=request.data,
            context={
                "project_id": project_id,
                "owned_by_id": request.user.id,
                "description_json": description.validated_data.get("description_json") or {},
                "description_binary": description.validated_data.get("description_binary") or None,
                "description_html": description_html,
            },
        )

        if serializer.is_valid():
            serializer.save()
            # capture the page transaction
            page_transaction.delay(
                new_description_html=description_html,
                old_description_html=None,
                page_id=serializer.data["id"],
                actor_id=str(request.user.id),
            )
            page = self.get_queryset().get(pk=serializer.data["id"])
            serializer = PageDetailSerializer(page)
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    @extend_schema(request=PageUpdateSerializer, responses={200: PageUpdateSerializer})
    def partial_update(self, request, slug, project_id, page_id):
        try:
            page = Page.objects.get(
                pk=page_id,
                workspace__slug=slug,
                projects__id=project_id,
                project_pages__deleted_at__isnull=True,
            )

            if page.is_locked:
                return Response({"error": "Page is locked"}, status=status.HTTP_400_BAD_REQUEST)

            if page.archived_at and "description_html" in request.data:
                return Response(
                    {"error_code": ERROR_CODES["PAGE_ARCHIVED"], "error_message": "PAGE_ARCHIVED"},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # Only update access if the page owner is the requesting  user
            if page.access != request.data.get("access", page.access) and page.owned_by_id != request.user.id:
                return Response(
                    {"error": "Access cannot be updated since this page is owned by someone else"},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            serializer = PageUpdateSerializer(page, data=request.data, partial=True)
            page_description = page.description_html
            if serializer.is_valid():
                # HTML sent here bypasses the editor: like the public API, it starts a new generation
                content_changed = (
                    "description_html" in serializer.validated_data
                    and serializer.validated_data["description_html"] != page_description
                )
                with transaction.atomic():
                    serializer.save(**(replaced_description() if content_changed else {}))
                    if content_changed:
                        serializer.instance.refresh_from_db(fields=["description_generation"])
                        notify_live_content_replaced(page=page.id)
                # capture the page transaction
                if serializer.validated_data.get("description_html"):
                    page_transaction.delay(
                        new_description_html=serializer.validated_data["description_html"],
                        old_description_html=page_description,
                        page_id=page_id,
                        actor_id=str(request.user.id),
                    )

                return Response(serializer.data, status=status.HTTP_200_OK)
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        except Page.DoesNotExist:
            return Response(
                {"error": "Access cannot be updated since this page is owned by someone else"},
                status=status.HTTP_400_BAD_REQUEST,
            )

    @extend_schema(
        request=PagePositionSerializer,
        responses={
            200: PagePositionResponseSerializer,
            400: OpenApiResponse(description="Invalid parent or anchor, or the page is archived"),
        },
    )
    def position(self, request, slug, project_id, page_id):
        """Move a page under a parent, before or after a sibling or at the end.

        Siblings are renumbered when needed. That needs no permission on them.
        """
        serializer = PagePositionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            with transaction.atomic():
                _, changed = move_page(
                    page_id,
                    project_id,
                    request.user,
                    serializer.validated_data["parent"],
                    before_id=serializer.validated_data.get("before"),
                    after_id=serializer.validated_data.get("after"),
                )
        except Page.DoesNotExist:
            return Response({"error": "Page not found"}, status=status.HTTP_404_NOT_FOUND)
        except PagePlacementError as error:
            return Response(placement_error_response(error), status=status.HTTP_400_BAD_REQUEST)
        visible = [
            page
            for page in changed
            if not page.archived_at and (page.access == Page.PUBLIC_ACCESS or page.owned_by_id == request.user.id)
        ]
        return Response(PagePositionResponseSerializer({"pages": visible}).data, status=status.HTTP_200_OK)

    @extend_schema(parameters=[TRACK_VISIT_PARAMETER], responses={200: PageWithIssuesSerializer})
    def retrieve(self, request, slug, project_id, page_id=None):
        page = self.get_queryset().filter(pk=page_id).first()
        track_visit = request.query_params.get("track_visit", "true").lower() == "true"

        # Guest access (guest_view_all_features) is enforced by ProjectPagePermission.
        if page is None:
            return Response({"error": "Page not found"}, status=status.HTTP_404_NOT_FOUND)
        else:
            issue_ids = PageLog.objects.filter(page_id=page_id, entity_name="issue").values_list(
                "entity_identifier", flat=True
            )
            data = PageDetailSerializer(page).data
            data["issue_ids"] = issue_ids
            if track_visit:
                recent_visited_task.delay(
                    slug=slug,
                    entity_name="page",
                    entity_identifier=page_id,
                    user_id=request.user.id,
                    project_id=project_id,
                )
            return Response(data, status=status.HTTP_200_OK)

    @extend_schema(request=None, responses={204: OpenApiResponse(description="Done")})
    def lock(self, request, slug, project_id, page_id):
        page = Page.objects.get(
            pk=page_id,
            workspace__slug=slug,
            projects__id=project_id,
            project_pages__deleted_at__isnull=True,
        )

        page.is_locked = True
        page.save()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(request=None, responses={204: OpenApiResponse(description="Done")})
    def unlock(self, request, slug, project_id, page_id):
        page = Page.objects.get(
            pk=page_id,
            workspace__slug=slug,
            projects__id=project_id,
            project_pages__deleted_at__isnull=True,
        )

        page.is_locked = False
        page.save()

        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(request=PageAccessSerializer, responses={204: OpenApiResponse(description="Done")})
    def access(self, request, slug, project_id, page_id):
        access = request.data.get("access", 0)
        page = Page.objects.get(
            pk=page_id,
            workspace__slug=slug,
            projects__id=project_id,
            project_pages__deleted_at__isnull=True,
        )

        # Only update access if the page owner is the requesting user
        if page.access != request.data.get("access", page.access) and page.owned_by_id != request.user.id:
            return Response(
                {"error": "Access cannot be updated since this page is owned by someone else"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        page.access = access
        page.save()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(filters=False)
    def list(self, request, slug, project_id):
        # PageSerializer carries no page body, but without defer() the query
        # still SELECTs (and, because the ArrayAgg annotations force a GROUP
        # BY over every selected column, also groups/compares) the full
        # description columns of every page — megabytes per row on real
        # wikis. This alone made the list endpoint take seconds on large
        # spaces and starve the API while it ran.
        queryset = self.get_queryset().defer(
            "description_json",
            "description_html",
            "description_binary",
            "description_stripped",
        )
        project = Project.objects.get(pk=project_id)
        if (
            ProjectMember.objects.filter(
                workspace__slug=slug,
                project_id=project_id,
                member=request.user,
                role=5,
                is_active=True,
            ).exists()
            and not project.guest_view_all_features
        ):
            queryset = queryset.filter(owned_by=request.user)
        pages = PageSerializer(queryset, many=True).data
        return Response(pages, status=status.HTTP_200_OK)

    @extend_schema(request=None, responses={200: ArchivedAtSerializer})
    def archive(self, request, slug, project_id, page_id):
        page = Page.objects.get(
            pk=page_id,
            workspace__slug=slug,
            projects__id=project_id,
            project_pages__deleted_at__isnull=True,
        )

        # only the owner or admin can archive the page
        if (
            ProjectMember.objects.filter(
                project_id=project_id, member=request.user, is_active=True, role__lte=15
            ).exists()
            and request.user.id != page.owned_by_id
        ):
            return Response(
                {"error": "Only the owner or admin can archive the page"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        UserFavorite.objects.filter(
            entity_type="page",
            entity_identifier=page_id,
            project_id=project_id,
            workspace__slug=slug,
        ).delete()

        unarchive_archive_page_and_descendants(page_id, datetime.now())

        return Response({"archived_at": str(datetime.now())}, status=status.HTTP_200_OK)

    @extend_schema(request=None, responses={204: OpenApiResponse(description="Done")})
    def unarchive(self, request, slug, project_id, page_id):
        page = Page.objects.get(
            pk=page_id,
            workspace__slug=slug,
            projects__id=project_id,
            project_pages__deleted_at__isnull=True,
        )

        # only the owner or admin can un archive the page
        if (
            ProjectMember.objects.filter(
                project_id=project_id, member=request.user, is_active=True, role__lte=15
            ).exists()
            and request.user.id != page.owned_by_id
        ):
            return Response(
                {"error": "Only the owner or admin can un archive the page"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # if parent archived then page will be un archived breaking hierarchy
        if page.parent_id and page.parent.archived_at:
            page.parent = None
            page.save(update_fields=["parent"])

        unarchive_archive_page_and_descendants(page_id, None)

        return Response(status=status.HTTP_204_NO_CONTENT)

    def destroy(self, request, slug, project_id, page_id):
        page = Page.objects.get(
            pk=page_id,
            workspace__slug=slug,
            projects__id=project_id,
            project_pages__deleted_at__isnull=True,
        )

        if page.archived_at is None:
            return Response(
                {"error": "The page should be archived before deleting"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if page.owned_by_id != request.user.id and (
            not ProjectMember.objects.filter(
                workspace__slug=slug,
                member=request.user,
                role=20,
                project_id=project_id,
                is_active=True,
            ).exists()
        ):
            return Response(
                {"error": "Only admin or owner can delete the page"},
                status=status.HTTP_403_FORBIDDEN,
            )

        # remove parent from all the children
        _ = Page.objects.filter(
            parent_id=page_id,
            projects__id=project_id,
            workspace__slug=slug,
            project_pages__deleted_at__isnull=True,
        ).update(parent=None)

        page.delete()
        # Delete the user favorite page
        UserFavorite.objects.filter(
            project=project_id,
            workspace__slug=slug,
            entity_identifier=page_id,
            entity_type="page",
        ).delete()
        # Delete the page from recent visit
        UserRecentVisit.objects.filter(
            project_id=project_id,
            workspace__slug=slug,
            entity_identifier=page_id,
            entity_name="page",
        ).delete(soft=False)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(responses={200: PageSummarySerializer})
    def summary(self, request, slug, project_id):
        queryset = (
            Page.objects.filter(workspace__slug=slug)
            .filter(
                projects__project_projectmember__member=self.request.user,
                projects__project_projectmember__is_active=True,
                projects__archived_at__isnull=True,
            )
            .filter(parent__isnull=True)
            .filter(Q(owned_by=request.user) | Q(access=0))
            .annotate(
                project=Exists(
                    ProjectPage.objects.filter(page_id=OuterRef("id"), project_id=self.kwargs.get("project_id"))
                )
            )
            .filter(project=True)
            .distinct()
        )

        project = Project.objects.get(pk=project_id)
        if (
            ProjectMember.objects.filter(
                workspace__slug=slug,
                project_id=project_id,
                member=request.user,
                role=ROLE.GUEST.value,
                is_active=True,
            ).exists()
            and not project.guest_view_all_features
        ):
            queryset = queryset.filter(owned_by=request.user)

        stats = queryset.aggregate(
            public_pages=Count(
                Case(
                    When(access=Page.PUBLIC_ACCESS, archived_at__isnull=True, then=1),
                    output_field=IntegerField(),
                )
            ),
            private_pages=Count(
                Case(
                    When(access=Page.PRIVATE_ACCESS, archived_at__isnull=True, then=1),
                    output_field=IntegerField(),
                )
            ),
            archived_pages=Count(Case(When(archived_at__isnull=False, then=1), output_field=IntegerField())),
        )

        return Response(stats, status=status.HTTP_200_OK)


class PageFavoriteViewSet(BaseViewSet):
    model = UserFavorite

    @extend_schema(request=None, responses={204: OpenApiResponse(description="Added to favorites")})
    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def create(self, request, slug, project_id, page_id):
        # 404 unless the page is in this project and visible to the user
        get_favorite_entities("page", request.user.id, project_id).get(pk=page_id, workspace__slug=slug)
        _ = UserFavorite.objects.create(
            project_id=project_id,
            entity_identifier=page_id,
            entity_type="page",
            user=request.user,
        )
        return Response(status=status.HTTP_204_NO_CONTENT)

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def destroy(self, request, slug, project_id, page_id):
        page_favorite = UserFavorite.objects.get(
            project=project_id,
            user=request.user,
            workspace__slug=slug,
            entity_identifier=page_id,
            entity_type="page",
        )
        page_favorite.delete(soft=False)
        return Response(status=status.HTTP_204_NO_CONTENT)


class PagesDescriptionViewSet(BaseViewSet):
    permission_classes = [ProjectPagePermission]

    @extend_schema(
        responses={(200, "application/octet-stream"): OpenApiResponse(OpenApiTypes.BINARY, description="Yjs document")}
    )
    def retrieve(self, request, slug, project_id, page_id):
        page = Page.objects.get(
            Q(owned_by=self.request.user) | Q(access=0),
            pk=page_id,
            workspace__slug=slug,
            projects__id=project_id,
            project_pages__deleted_at__isnull=True,
        )
        binary_data = page.description_binary

        def stream_data():
            if binary_data:
                yield binary_data
            else:
                yield b""

        response = StreamingHttpResponse(stream_data(), content_type="application/octet-stream")
        response["Content-Disposition"] = 'attachment; filename="page_description.bin"'
        # read from the same row as the binary, so the two always belong together
        response[GENERATION_HEADER] = str(page.description_generation)
        return response

    @extend_schema(
        request=PageBinaryUpdateSerializer,
        responses={
            200: MessageResponseSerializer,
            409: OpenApiResponse(description="The body was replaced since the given description_generation"),
        },
    )
    def partial_update(self, request, slug, project_id, page_id):
        # The row stays locked until the save commits, so a body replaced outside the
        # editor cannot land between the generation check and the save.
        with transaction.atomic():
            return self._update_description(request, slug, project_id, page_id)

    def _update_description(self, request, slug, project_id, page_id):
        page = (
            Page.objects.filter(
                Q(owned_by=self.request.user) | Q(access=0),
                pk=page_id,
                workspace__slug=slug,
                projects__id=project_id,
                project_pages__deleted_at__isnull=True,
            )
            .select_for_update(of=("self",))
            .get()
        )

        if page.is_locked:
            return Response(
                {
                    "error_code": ERROR_CODES["PAGE_LOCKED"],
                    "error_message": "PAGE_LOCKED",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        if page.archived_at:
            return Response(
                {
                    "error_code": ERROR_CODES["PAGE_ARCHIVED"],
                    "error_message": "PAGE_ARCHIVED",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Store the old description_html before saving (needed for both tasks)
        old_description_html = page.description_html

        # Serialize the existing instance
        existing_instance = json.dumps({"description_html": old_description_html}, cls=DjangoJSONEncoder)

        # Use serializer for validation and update
        serializer = PageBinaryUpdateSerializer(page, data=request.data, partial=True)
        if serializer.is_valid():
            generation = serializer.validated_data.pop("description_generation", None)
            # Without a generation (a client from before generations) the save is taken as before.
            if generation is not None and generation != page.description_generation:
                return Response(
                    {
                        "error_code": ERROR_CODES["PAGE_DESCRIPTION_REPLACED"],
                        "error_message": "PAGE_DESCRIPTION_REPLACED",
                        "description_generation": page.description_generation,
                    },
                    status=status.HTTP_409_CONFLICT,
                )
            serializer.save()

            # Capture the page transaction
            if serializer.validated_data.get("description_html"):
                page_transaction.delay(
                    new_description_html=serializer.validated_data["description_html"],
                    old_description_html=old_description_html,
                    page_id=page_id,
                    actor_id=str(request.user.id),
                )

            # Run background tasks
            track_page_version.delay(
                page_id=page_id,
                existing_instance=existing_instance,
                user_id=request.user.id,
            )
            return Response({"message": "Updated successfully"})
        else:
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class PageLiveAccessEndpoint(BaseAPIView):
    """What the live server lets this user do in the page's collaborative document."""

    permission_classes = [ProjectPagePermission]

    @extend_schema(responses={200: PageLiveAccessSerializer})
    def get(self, request, slug, project_id, page_id):
        page = Page.objects.get(
            Q(owned_by=self.request.user) | Q(access=0),
            pk=page_id,
            workspace__slug=slug,
            projects__id=project_id,
            project_pages__deleted_at__isnull=True,
        )
        can_edit = (
            not page.is_locked
            and page.archived_at is None
            and ProjectPagePermission().has_page_access(request, self, "PATCH")
        )
        return Response({"access": "edit" if can_edit else "read", "generation": page.description_generation})


class PageDuplicateEndpoint(BaseAPIView):
    permission_classes = [ProjectPagePermission]

    @extend_schema(request=None, responses={201: PageDetailSerializer})
    def post(self, request, slug, project_id, page_id):
        page = Page.objects.get(
            pk=page_id,
            workspace__slug=slug,
            projects__id=project_id,
            project_pages__deleted_at__isnull=True,
        )

        # check for permission
        if page.access == Page.PRIVATE_ACCESS and page.owned_by_id != request.user.id:
            return Response({"error": "Permission denied"}, status=status.HTTP_403_FORBIDDEN)

        # get all the project ids where page is present
        project_ids = ProjectPage.objects.filter(page_id=page_id).values_list("project_id", flat=True)

        page.pk = None
        page.name = f"{page.name} (Copy)"
        page.description_binary = None
        page.owned_by = request.user
        page.created_by = request.user
        page.updated_by = request.user
        page.sort_order = next_sort_order(project_id, page.parent_id)
        page.save()

        for project_id in project_ids:
            ProjectPage.objects.create(
                workspace_id=page.workspace_id,
                project_id=project_id,
                page_id=page.id,
                created_by_id=page.created_by_id,
                updated_by_id=page.updated_by_id,
            )

        page_transaction.delay(
            new_description_html=page.description_html,
            old_description_html=None,
            page_id=page.id,
        )

        # Copy the s3 objects uploaded in the page
        copy_s3_objects_of_description_and_assets.delay(
            entity_name="PAGE",
            entity_identifier=page.id,
            project_id=project_id,
            slug=slug,
            user_id=request.user.id,
        )

        page = (
            Page.objects.filter(pk=page.id)
            .annotate(
                project_ids=Coalesce(
                    ArrayAgg("projects__id", distinct=True, filter=~Q(projects__id=True)),
                    Value([], output_field=ArrayField(UUIDField())),
                )
            )
            .first()
        )
        serializer = PageDetailSerializer(page)
        return Response(serializer.data, status=status.HTTP_201_CREATED)
