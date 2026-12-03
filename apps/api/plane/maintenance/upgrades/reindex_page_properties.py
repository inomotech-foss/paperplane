# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Rebuild the property index of every page from its body.

Until pages were re-indexed on save, only the Confluence importer wrote the
index, so a page-properties report showed a page's properties as they were
imported, not as they were edited since. This brings every page in line once;
from then on each save keeps it there (plane.utils.page_index).

Soft-deleted pages are included, so a page restored later reports its
current properties too. Only property rows change: tasks and decisions keep
the rows the importer wrote. Running it again changes nothing.
"""

import logging

from django.db.models import QuerySet

from plane.db.models import Page
from plane.maintenance.upgrade import Batch, DataUpgrade, JsonValue, keyset_batch
from plane.utils.page_index import reindex_page_properties

logger = logging.getLogger("plane.maintenance")

# Only the id is loaded per batch; each page's body is read on its own, as
# bodies can be megabytes.
BATCH_SIZE = 50


def _pages() -> QuerySet[Page]:
    return Page.all_objects.only("id")


def step(cursor: JsonValue) -> Batch:
    after = cursor if isinstance(cursor, str) else None
    pages, following = keyset_batch(_pages(), after, BATCH_SIZE)
    counts = {"scanned": len(pages), "reindexed": 0, "unchanged": 0, "failed": 0}
    for page in pages:
        try:
            counts["reindexed" if reindex_page_properties(page.id) else "unchanged"] += 1
        except Exception:
            counts["failed"] += 1
            logger.exception("Could not re-index the properties of page %s", page.id)
    return Batch(cursor=following, counts=counts)


UPGRADE = DataUpgrade(
    name="2026_12_reindex_page_properties",
    description="Rebuild the property index that page-properties reports read from the current body of every "
    "page, so properties edited since the Confluence import show in the reports.",
    step=step,
)
