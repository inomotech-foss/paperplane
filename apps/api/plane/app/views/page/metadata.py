# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""A page's document control fields: owner and classification.

Whoever may edit the page body may change them, under the same rules (not
locked, not archived). They are part of the page's content: the change is
recorded as a page version and, in projects with page approvals, shows as an
unapproved change until a new version is approved.
"""

import json

from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.response import Response

from plane.app.permissions import ProjectPagePermission
from plane.bgtasks.page_version_task import track_page_version
from plane.db.models import Page
from plane.utils import page_metadata
from plane.utils.page_metadata import PageMetadataSerializer, PageMetadataUpdateSerializer

from ..base import BaseAPIView
from .approval import project_page


class PageMetadataEndpoint(BaseAPIView):
    permission_classes = [ProjectPagePermission]

    @extend_schema(responses={200: PageMetadataSerializer})
    def get(self, request, slug, project_id, page_id):
        page = project_page(slug, project_id, page_id, request.user)
        if page is None:
            return Response({"error": "Page not found"}, status=status.HTTP_404_NOT_FOUND)
        return Response(
            page_metadata.display(page.metadata, workspace_id=page.workspace_id, user=request.user),
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        request=PageMetadataUpdateSerializer,
        responses={200: PageMetadataSerializer, 400: OpenApiResponse(description="Invalid, locked or archived")},
    )
    def patch(self, request, slug, project_id, page_id):
        """Set the owner and/or the classification; null clears a field, a field left out is kept."""
        page = project_page(slug, project_id, page_id, request.user)
        if page is None:
            return Response({"error": "Page not found"}, status=status.HTTP_404_NOT_FOUND)
        with transaction.atomic():
            page = Page.objects.select_for_update().get(pk=page.pk)
            if page.is_locked:
                return Response({"error": "Page is locked"}, status=status.HTTP_400_BAD_REQUEST)
            if page.archived_at:
                return Response({"error": "Page is archived"}, status=status.HTTP_400_BAD_REQUEST)
            before = page.metadata or {}
            after = page_metadata.validate_update(request.data, before)
            changed = not page_metadata.metadata_equal(before, after)
            if changed:
                page.metadata = after
                page.save(update_fields=["metadata", "updated_at", "updated_by"])
                existing_instance = json.dumps(
                    {"description_html": page.description_html, "metadata": before}, cls=DjangoJSONEncoder
                )
                transaction.on_commit(
                    lambda: track_page_version.delay(
                        page_id=str(page.id), existing_instance=existing_instance, user_id=str(request.user.id)
                    )
                )
        return Response(
            page_metadata.display(page.metadata, workspace_id=page.workspace_id, user=request.user),
            status=status.HTTP_200_OK,
        )
