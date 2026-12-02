# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Move the "Document status" tables of pages imported from Confluence into the page metadata.

The table at the top of a controlled document (Owner, Classification,
Status, Approved on, Approved by) is replaced by structured fields: owner and
classification go into Page.metadata, status and approval are what the page's
approval record says. The rows are removed from the body, and the table and
its heading when no row is left (see extract_document_status).

The version in force must keep matching the page, or every converted page
would show unapproved changes:

- In force is a baseline: the baseline version is converted the same way into
  a new version, the approval's baseline_version points to it, and a
  "converted" event records the switch with both versions. A baseline was
  never an approval, and the wording is unchanged, so nobody's decision is
  rewritten. The old baseline version stays, frozen, as the event's record.
- In force is an approved version: the page is skipped. An approval is a
  person's decision about exactly that version and is never re-pointed. The
  table goes when the page is next edited and approved.
- Nothing in force: the body is converted, and the approval the table recorded
  is kept in metadata["legacy"] so a later baseline still carries it over.

The current body is converted whether or not it differs from the version in
force, so a page with unapproved changes keeps exactly those changes.

Soft-deleted pages are included. A page that was edited while it was being
converted is skipped (raced) and picked up when the upgrade runs again.
Running again changes nothing: a converted page has no table left.
"""

import logging
from collections import Counter

from django.db import transaction
from django.utils import timezone

from plane.db.models import Page, PageApproval, PageApprovalEvent, PageVersion
from plane.importers.confluence.document_status import extract_document_status
from plane.importers.confluence.loader import ConfluenceLoader
from plane.maintenance.upgrade import Batch, DataUpgrade, JsonValue, keyset_batch
from plane.utils import page_metadata
from plane.utils.content_validator import validate_html_content
from plane.utils.html_processor import strip_tags
from plane.utils.live_content import notify_live_content_replaced

logger = logging.getLogger("plane.maintenance")

BATCH_SIZE = 10

SCANNED = "scanned"
CONVERTED = "converted"
BASELINE_CONVERTED = "baseline_converted"
APPROVED_SKIPPED = "approved_skipped"
UNCHANGED = "unchanged"
RACED = "raced"
FAILED = "failed"

CONVERTED_COMMENT = (
    "Data upgrade: Document status table moved into the page metadata (owner, classification); "
    "the wording is unchanged. The previous baseline version is kept."
)


def _clean(html: str) -> str:
    is_valid, error, clean = validate_html_content(html)
    if not is_valid:
        raise ValueError(error)
    return clean or "<p></p>"


def _pages():
    pages = Page.all_objects.filter(external_source=ConfluenceLoader.EXTERNAL_SOURCE)
    return pages.defer("description_json", "description_binary", "description_stripped")


def _convert_baseline(page: Page, approval: PageApproval, metadata: dict) -> bool:
    """Re-point the baseline to a converted copy. False when the baseline has no table."""
    baseline = approval.baseline_version
    status = extract_document_status(baseline.description_html or "")
    if status is None:
        return False
    html = _clean(status.html)
    version_metadata = page_metadata.with_content(
        baseline.metadata or {},
        metadata.get(page_metadata.OWNER),
        metadata.get(page_metadata.CLASSIFICATION),
    )
    version = PageVersion.objects.create(
        workspace_id=baseline.workspace_id,
        page_id=page.id,
        owned_by_id=approval.baselined_by_id or baseline.owned_by_id,
        last_saved_at=timezone.now(),
        description_html=html,
        description_stripped=strip_tags(html),
        description_json={},
        description_binary=None,
        metadata=version_metadata,
        sub_pages_data={},
    )
    approval.baseline_version = version
    approval.save(update_fields=["baseline_version", "updated_at"])
    PageApprovalEvent.objects.create(
        workspace_id=approval.workspace_id,
        project_id=approval.project_id,
        page_id=page.id,
        version=version,
        action=PageApprovalEvent.CONVERTED,
        # nobody ran it: the upgrade did
        actor_id=None,
        comment=f"{CONVERTED_COMMENT} Previous baseline version: {baseline.id}.",
        next_review_date=approval.next_review_date,
    )
    return True


def _upgrade_page(page: Page) -> str:
    try:
        status = extract_document_status(page.description_html or "")
        if status is None:
            return UNCHANGED
        new_html = _clean(status.html)
    except Exception:
        logger.exception("Could not read the document status of page %s", page.id)
        return FAILED

    approval = PageApproval.all_objects.select_related("baseline_version").filter(page_id=page.id).first()
    kind = approval.in_force_kind if approval is not None else None
    if kind == PageApproval.IN_FORCE_APPROVED:
        return APPROVED_SKIPPED

    metadata = page_metadata.from_document_status(
        page.metadata or {}, status, page.workspace_id, keep_legacy=kind is None
    )
    try:
        return _write(page, approval, kind, new_html, metadata)
    except Exception:
        logger.exception("Could not move the document status of page %s into its metadata", page.id)
        return FAILED


def _write(page: Page, approval: PageApproval | None, kind: str | None, new_html: str, metadata: dict) -> str:
    """Writes the converted page, and its converted baseline, in one transaction."""
    with transaction.atomic():
        written = Page.all_objects.filter(pk=page.pk, description_html=page.description_html).update(
            description_html=new_html,
            description_stripped=strip_tags(new_html),
            description_binary=None,
            description_json={},
            metadata=metadata,
        )
        if not written:
            logger.info("Page %s changed while its document status was converted, skipped", page.id)
            return RACED
        baseline_converted = False
        if kind == PageApproval.IN_FORCE_BASELINE and approval is not None:
            locked = PageApproval.all_objects.select_for_update(of=("self",)).select_related("baseline_version")
            baseline_converted = _convert_baseline(page, locked.get(pk=approval.pk), metadata)
        # the converted body in the history; frozen versions are never touched
        PageVersion.objects.create(
            workspace_id=page.workspace_id,
            page_id=page.id,
            owned_by_id=page.owned_by_id,
            last_saved_at=timezone.now(),
            description_html=new_html,
            description_json={},
            description_binary=None,
            metadata=metadata,
            sub_pages_data={},
        )
        # an open document would otherwise save the table back
        notify_live_content_replaced(page=page.id, description_html=new_html)
    return BASELINE_CONVERTED if baseline_converted else CONVERTED


def step(cursor: JsonValue) -> Batch:
    pages, following = keyset_batch(_pages(), cursor if isinstance(cursor, str) else None, BATCH_SIZE)
    keys = (SCANNED, CONVERTED, BASELINE_CONVERTED, APPROVED_SKIPPED, UNCHANGED, RACED, FAILED)
    counts = Counter({key: 0 for key in keys})
    counts[SCANNED] = len(pages)
    for page in pages:
        counts[_upgrade_page(page)] += 1
    return Batch(cursor=following, counts=dict(counts))


UPGRADE = DataUpgrade(
    name="2026_12_document_status_to_metadata",
    description="Move the Document status tables of pages imported from Confluence into the page metadata",
    step=step,
)
