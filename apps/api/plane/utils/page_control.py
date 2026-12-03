# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Managed pages and snapshots, both built on the page lock.

Plane's lock (`Page.is_locked`) already keeps a page's content from changing,
in the editor, the app API, API v1 and MCP alike. It has no owner, though:
whoever may edit the page may lift it. Two kinds of page add the owner:

- A managed page is a record an integration generates. `managed_by` names the
  bot user whose API token writes it. The page is locked, so people read it
  but cannot edit it, and API v1 lets only that user change it. The bot marks
  a page managed itself (API v1 `managed: true`) and may release it again;
  in the app, only a project admin can unlock it, which releases it.
- A snapshot is a copy of a page taken for an audit or a management review
  (`frozen_at`). It is locked for good: nobody can unlock or change it, the
  managing bot included. It can still be moved, archived or deleted like any
  page; how long it is kept is a retention question, not a content one.
"""

from django.db.models import Q
from django.utils import timezone

from plane.bgtasks.copy_s3_object import copy_s3_objects_of_description_and_assets
from plane.bgtasks.page_transaction_task import page_transaction
from plane.bgtasks.page_version_task import track_page_version
from plane.db.models import Page, ProjectPage
from plane.utils.error_codes import ERROR_CODES
from plane.utils.page_approval import is_project_admin
from plane.utils.page_order import next_sort_order


class PageControlError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message

    def payload(self):
        return {"error": self.message, "error_code": ERROR_CODES[self.code], "error_message": self.code}


def frozen_error():
    return PageControlError("PAGE_FROZEN", "This page is a snapshot and cannot be changed")


def managed_error():
    return PageControlError("PAGE_MANAGED", "This page is managed by an integration; only its bot can change it")


def bots_only_error():
    return PageControlError("PAGE_MANAGED", "Only a bot user's API token can manage a page")


def may_write_locked(page, user):
    """Whether `user` may change the content of this locked page: its managing bot, unless it is a snapshot."""
    return (
        page.is_locked
        and page.frozen_at is None
        and page.managed_by_id is not None
        and page.managed_by_id == getattr(user, "id", None)
    )


def managed_changes(page, user, managed):
    """The fields that mark a page managed by `user`, or release it.

    `page` is None for a page about to be created. Raises PageControlError when
    the user may not do it.
    """
    if page is not None and page.frozen_at is not None:
        raise frozen_error()
    if managed:
        if not getattr(user, "is_bot", False):
            raise bots_only_error()
        if page is not None and page.managed_by_id not in (None, user.id):
            raise managed_error()
        return {"managed_by": user, "is_locked": True}
    if page is None or page.managed_by_id is None:
        return {}
    if page.managed_by_id != user.id:
        raise managed_error()
    return {"managed_by": None, "is_locked": False}


def check_unlock(page, user, project_id):
    """Raises when `user` may not lift the lock in the app. A project admin may release a managed page."""
    if page.frozen_at is not None:
        raise frozen_error()
    if page.managed_by_id is not None and page.managed_by_id != user.id and not is_project_admin(user.id, project_id):
        raise managed_error()


def copy_page(page, project_id, user, *, name, parent_id, frozen=False):
    """A new page with the content of `page`, in every project `page` is in.

    The page duplicate and the snapshot share this. A copy is a page of its
    own: the managing bot, the external id (which names one page to an
    integration) and the snapshot mark stay with the original. A plain lock is
    kept, as the duplicate always did. Follow with `queue_copy_tasks`.
    """
    project_ids = list(ProjectPage.objects.filter(page_id=page.id).values_list("project_id", flat=True))
    plain_lock = page.is_locked and page.managed_by_id is None and page.frozen_at is None

    page.pk = None
    page._state.adding = True
    page.name = name
    page.parent_id = parent_id
    page.description_binary = None
    page.owned_by = user
    page.created_by = user
    page.updated_by = user
    page.managed_by = None
    page.external_id = None
    page.external_source = None
    page.is_locked = frozen or plain_lock
    page.frozen_at = timezone.now() if frozen else None
    page.sort_order = next_sort_order(project_id, parent_id)
    page.save()

    for linked_project_id in project_ids:
        ProjectPage.objects.create(
            workspace_id=page.workspace_id,
            project_id=linked_project_id,
            page_id=page.id,
            created_by_id=page.created_by_id,
            updated_by_id=page.updated_by_id,
        )
    return page


def queue_copy_tasks(page, project_id, slug, user_id, *, version=False):
    """What a new copy needs after it is saved: its index and page log, its own
    copies of the images in it, and with `version` a first version that
    records the content it was given."""
    page_transaction.delay(new_description_html=page.description_html, old_description_html=None, page_id=page.id)
    if version:
        track_page_version.delay(page_id=str(page.id), existing_instance=None, user_id=str(user_id))
    copy_s3_objects_of_description_and_assets.delay(
        entity_name="PAGE",
        entity_identifier=page.id,
        project_id=project_id,
        slug=slug,
        user_id=user_id,
    )


def snapshot_name(page, label=""):
    """The default title of a snapshot: the page's name, the label or else today's date."""
    return f"{page.name} - Snapshot {label or timezone.localdate().isoformat()}"


def readable_page(slug, project_id, page_id, user):
    """The page if `user` may read it: in the project, and public or their own."""
    return (
        Page.objects.filter(
            Q(owned_by=user) | Q(access=Page.PUBLIC_ACCESS),
            pk=page_id,
            workspace__slug=slug,
            projects__id=project_id,
            project_pages__deleted_at__isnull=True,
        )
        .distinct()
        .first()
    )
