# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from collections import Counter
from unittest import mock

import pytest

from plane.db.models import Page, PageIndexEntry
from plane.maintenance.upgrade import JsonValue
from plane.maintenance.upgrades import UPGRADES, document_status_to_metadata, reindex_page_properties
from plane.maintenance.upgrades.reindex_page_properties import UPGRADE, step

pytestmark = [pytest.mark.unit, pytest.mark.django_db]

TABLE = "<table><tbody><tr><th>Status</th><td>{}</td></tr></tbody></table>"


def _run() -> Counter[str]:
    totals: Counter[str] = Counter()
    cursor: JsonValue = None
    while True:
        batch = step(cursor)
        totals.update(batch.counts)
        cursor = batch.cursor
        if cursor is None:
            return totals


def _page(workspace, user, status, **extra):
    return Page.objects.create(
        name="Control", workspace=workspace, owned_by=user, description_html=TABLE.format(status), **extra
    )


def _status(page):
    return list(PageIndexEntry.objects.filter(page=page, kind="property").values_list("value", flat=True))


def test_runs_after_the_document_status_moved_into_the_metadata():
    """That upgrade rewrites bodies without re-indexing them."""
    assert UPGRADES.index(UPGRADE) > UPGRADES.index(document_status_to_metadata.UPGRADE)


def test_brings_the_index_of_every_page_in_line_with_its_body(workspace, create_user):
    edited = _page(workspace, create_user, "100%")
    # what the importer wrote before the page was edited
    PageIndexEntry.objects.create(workspace=workspace, page=edited, kind="property", key="Status", value="0%")
    current = _page(workspace, create_user, "50%")
    PageIndexEntry.objects.create(workspace=workspace, page=current, kind="property", key="Status", value="50%")
    deleted = _page(workspace, create_user, "10%")
    deleted.delete()

    totals = _run()

    assert _status(edited) == ["100%"]
    assert _status(current) == ["50%"]
    assert list(PageIndexEntry.all_objects.filter(page=deleted).values_list("value", flat=True)) == ["10%"]
    assert totals == Counter(scanned=3, reindexed=2, unchanged=1, failed=0)


def test_a_second_run_changes_nothing(workspace, create_user):
    _page(workspace, create_user, "100%")
    _run()

    assert _run() == Counter(scanned=1, reindexed=0, unchanged=1, failed=0)


def test_works_in_batches(workspace, create_user, monkeypatch):
    monkeypatch.setattr(reindex_page_properties, "BATCH_SIZE", 2)
    for status in ("1", "2", "3"):
        _page(workspace, create_user, status)

    first = step(None)

    assert first.counts["scanned"] == 2
    assert isinstance(first.cursor, str)
    assert _run()["scanned"] == 3


def test_a_failing_page_is_counted_and_the_rest_go_on(workspace, create_user):
    pages = [_page(workspace, create_user, "1"), _page(workspace, create_user, "2")]
    failing = min(pages, key=lambda page: page.pk)
    original = reindex_page_properties.reindex_page_properties

    def flaky(page_id):
        if page_id == failing.pk:
            raise RuntimeError("boom")
        return original(page_id)

    with mock.patch.object(reindex_page_properties, "reindex_page_properties", flaky):
        totals = _run()

    assert totals == Counter(scanned=2, reindexed=1, unchanged=0, failed=1)
