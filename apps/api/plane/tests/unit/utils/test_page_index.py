# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import uuid

import pytest

from plane.bgtasks.page_transaction_task import page_transaction
from plane.db.models import Page, PageIndexEntry
from plane.utils.page_index import property_entries, reindex_page_properties

# A control page as the editor saves it: the importer's `details` macro is a plain table by now
CONTROL = (
    "<h3>Control details</h3>"
    "<table><tbody>"
    '<tr><th colspan="1" rowspan="1"><p>Requirement</p></th><td><p>Test information shall be protected.</p></td></tr>'
    "<tr><th><p>Status</p></th><td><p>100%</p></td></tr>"
    '<tr><th><p>Applicable</p></th><td><p><span data-background-color="green">yes</span></p></td></tr>'
    "</tbody></table>"
)


def _rows(entries):
    return [(entry.key, entry.value, entry.colour, entry.order) for entry in entries]


@pytest.mark.unit
class TestPropertyEntries:
    def test_reads_the_rows_of_a_properties_table_in_page_order(self, db):
        assert _rows(property_entries(CONTROL)) == [
            ("Requirement", "Test information shall be protected.", "", 0),
            ("Status", "100%", "", 1),
            ("Applicable", "yes", "green", 2),
        ]

    def test_a_name_in_a_plain_cell_counts_too(self, db):
        html = "<table><tbody><tr><td>Owner</td><td>Lead developer</td></tr></tbody></table>"

        assert _rows(property_entries(html)) == [("Owner", "Lead developer", "", 0)]

    def test_the_header_row_of_an_ordinary_table_is_not_a_property(self, db):
        html = (
            "<table><tbody><tr><th>Status</th><th>Owner</th></tr>"
            "<tr><td>Open</td><td>Lead developer</td></tr></tbody></table>"
        )

        assert _rows(property_entries(html)) == [("Open", "Lead developer", "", 0)]

    def test_a_row_without_a_name_or_a_value_is_skipped(self, db):
        html = "<table><tbody><tr><th></th><td>x</td></tr><tr><th>Only a name</th></tr></tbody></table>"

        assert property_entries(html) == []

    def test_a_value_mixing_a_lozenge_with_text_has_no_colour(self, db):
        html = '<table><tbody><tr><th>Status</th><td><span data-background-color="green">yes</span> but</td></tr>'
        html += "</tbody></table>"

        assert _rows(property_entries(html)) == [("Status", "yes but", "", 0)]

    def test_a_mentioned_user_reads_as_their_name(self, db, create_user):
        create_user.display_name = "jane"
        create_user.save()
        html = (
            "<table><tbody><tr><th>Owner</th><td><p>"
            f'<mention-component entity_identifier="{create_user.id}" entity_name="user_mention"></mention-component>'
            "</p></td></tr></tbody></table>"
        )

        assert _rows(property_entries(html)) == [("Owner", "jane", "", 0)]

    def test_an_unknown_mention_reads_as_nothing(self, db):
        html = (
            '<table><tbody><tr><th>Owner</th><td><mention-component entity_identifier="not-a-uuid" '
            'entity_name="user_mention"></mention-component></td></tr></tbody></table>'
        )

        assert _rows(property_entries(html)) == [("Owner", "", "", 0)]

    def test_a_long_name_is_cut_to_the_column(self, db):
        html = f"<table><tbody><tr><th>{'k' * 300}</th><td>v</td></tr></tbody></table>"

        assert property_entries(html)[0].key == "k" * 255

    def test_no_body_has_no_properties(self, db):
        assert property_entries(None) == []
        assert property_entries("") == []


@pytest.fixture
def page(workspace, create_user):
    return Page.objects.create(name="A.8.33", workspace=workspace, owned_by=create_user, description_html=CONTROL)


def _index(page, kind=PageIndexEntry.PROPERTY):
    return list(
        PageIndexEntry.objects.filter(page=page, kind=kind).order_by("sort_order").values_list("key", "value", "color")
    )


@pytest.mark.unit
@pytest.mark.django_db
class TestReindexPageProperties:
    def test_writes_the_properties_of_the_body(self, page):
        assert reindex_page_properties(page.id) is True

        assert _index(page) == [
            ("Requirement", "Test information shall be protected.", ""),
            ("Status", "100%", ""),
            ("Applicable", "yes", "green"),
        ]

    def test_replaces_what_the_importer_wrote(self, page, workspace):
        PageIndexEntry.objects.create(workspace=workspace, page=page, kind="property", key="Status", value="0%")
        PageIndexEntry.objects.create(workspace=workspace, page=page, kind="property", key="Gone", value="x")

        reindex_page_properties(page.id)

        assert [key for key, _, _ in _index(page)] == ["Requirement", "Status", "Applicable"]
        # removed for good, not soft deleted
        assert not PageIndexEntry.all_objects.filter(page=page, key="Gone").exists()

    def test_keeps_tasks_and_decisions(self, page, workspace):
        PageIndexEntry.objects.create(workspace=workspace, page=page, kind="task", value="Review access")
        PageIndexEntry.objects.create(
            workspace=workspace, page=page, kind="decision", value="Use SSO", is_complete=True
        )

        reindex_page_properties(page.id)

        assert _index(page, PageIndexEntry.TASK) == [("", "Review access", "")]
        assert _index(page, PageIndexEntry.DECISION) == [("", "Use SSO", "")]

    def test_an_unchanged_index_is_left_alone(self, page):
        reindex_page_properties(page.id)
        ids = set(PageIndexEntry.objects.filter(page=page).values_list("id", flat=True))

        assert reindex_page_properties(page.id) is False
        assert set(PageIndexEntry.objects.filter(page=page).values_list("id", flat=True)) == ids

    def test_a_body_without_properties_empties_the_index(self, page):
        reindex_page_properties(page.id)
        Page.objects.filter(pk=page.pk).update(description_html="<p>No table</p>")

        assert reindex_page_properties(page.id) is True
        assert _index(page) == []

    def test_a_missing_page_is_nothing_to_do(self, db):
        assert reindex_page_properties(uuid.uuid4()) is False


@pytest.mark.unit
@pytest.mark.django_db
class TestSaveReindexes:
    """Every save of the body queues page_transaction, so that is where the index follows the body."""

    def test_an_edited_status_shows_in_the_index(self, page, create_user):
        reindex_page_properties(page.id)
        edited = CONTROL.replace("100%", "50%")
        Page.objects.filter(pk=page.pk).update(description_html=edited)

        page_transaction(edited, CONTROL, page.id, actor_id=str(create_user.id))

        assert ("Status", "50%", "") in _index(page)

    def test_the_index_is_read_from_the_stored_body(self, page, create_user):
        """A task that runs late indexes the latest body, not the one it was queued with."""
        page_transaction("<p>an older body</p>", None, page.id)

        assert ("Status", "100%", "") in _index(page)

    def test_a_failing_index_does_not_stop_the_page_log(self, page, create_user, monkeypatch):
        def fail(page_id):
            raise RuntimeError("boom")

        monkeypatch.setattr("plane.bgtasks.page_transaction_task.reindex_page_properties", fail)
        mention = (
            f'<mention-component id="7d3c7f0e-4c1c-4b55-9a77-0a8f3a4b1c2d" entity_identifier="{create_user.id}" '
            'entity_name="user_mention"></mention-component>'
        )

        page_transaction(mention, None, page.id)

        assert page.page_log.filter(entity_name="user_mention").exists()
