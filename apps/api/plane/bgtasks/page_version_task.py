# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Python imports
import json


# Third party imports
from celery import shared_task

# Django imports
from django.utils import timezone

# Module imports
from plane.db.models import Page, PageVersion
from plane.utils.page_approval import frozen_version_ids
from plane.utils.page_metadata import metadata_equal
from plane.utils.exception_logger import log_exception

# Window in which consecutive edits by the same user coalesce into one version
PAGE_VERSION_COALESCE_WINDOW = 600

# Number of versions kept per page
PAGE_VERSION_RETENTION_LIMIT = 100


@shared_task
def track_page_version(page_id, existing_instance, user_id):
    try:
        # Get the page
        page = Page.objects.get(id=page_id)

        # Get the current instance
        current_instance = json.loads(existing_instance) if existing_instance is not None else {}
        sub_pages = {}

        # Create a version if description_html is updated, or the metadata
        # (owner, classification) when the caller passed what it was before
        body_changed = current_instance.get("description_html") != page.description_html
        metadata_changed = "metadata" in current_instance and not metadata_equal(
            current_instance.get("metadata"), page.metadata
        )
        if body_changed or metadata_changed:
            # Versions an approval refers to are records; edits never go into them
            frozen = frozen_version_ids(page_id)
            # Fetch the latest page version
            page_version = PageVersion.objects.filter(page_id=page_id).order_by("-last_saved_at").first()

            # Get the latest page version if it exists and is owned by the user
            if (
                page_version
                and page_version.id not in frozen
                and str(page_version.owned_by_id) == str(user_id)
                and (timezone.now() - page_version.last_saved_at).total_seconds() <= PAGE_VERSION_COALESCE_WINDOW
            ):
                page_version.description_html = page.description_html
                page_version.description_binary = page.description_binary
                page_version.description_json = page.description_json
                page_version.description_stripped = page.description_stripped
                page_version.metadata = page.metadata or {}
                page_version.sub_pages_data = sub_pages
                page_version.save(
                    update_fields=[
                        "description_html",
                        "description_binary",
                        "description_json",
                        "description_stripped",
                        "metadata",
                        "sub_pages_data",
                        "updated_at",
                    ]
                )
            else:
                # Create a new page version
                PageVersion.objects.create(
                    page_id=page_id,
                    workspace_id=page.workspace_id,
                    description_json=page.description_json,
                    description_html=page.description_html,
                    description_binary=page.description_binary,
                    description_stripped=page.description_stripped,
                    metadata=page.metadata or {},
                    owned_by_id=user_id,
                    last_saved_at=timezone.now(),
                    sub_pages_data=sub_pages,
                )
            # Trim the oldest version once the page is over the retention limit
            # (approval records are kept and not counted)
            prunable = PageVersion.objects.filter(page_id=page_id).exclude(id__in=frozen)
            if prunable.count() > PAGE_VERSION_RETENTION_LIMIT:
                # Delete the old page version
                prunable.order_by("last_saved_at").first().delete()

        return
    except Page.DoesNotExist:
        return
    except Exception as e:
        log_exception(e)
        return
