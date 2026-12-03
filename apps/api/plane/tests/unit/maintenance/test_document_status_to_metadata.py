# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from collections import Counter
from unittest import mock

import pytest

from plane.db.models import Page, PageApproval, PageApprovalEvent, PageVersion, Project, ProjectPage
from plane.maintenance.upgrades import UPGRADES
from plane.maintenance.upgrades import document_status_to_metadata as upgrade
from plane.utils import live_content, page_approval

STATUS = (
    "<h1>Document status</h1><table><tbody>"
    "<tr><th>Owner</th><td>{owner}</td></tr>"
    "<tr><th>Classification</th><td>Internal</td></tr>"
    "<tr><th>Status</th><td>approved</td></tr>"
    "<tr><th>Approved on</th><td>03.11.2025</td></tr>"
    "<tr><th>Approved by</th><td>Roger Knecht</td></tr>"
    "</tbody></table><p>Policy text</p>"
)

pytestmark = [pytest.mark.unit, pytest.mark.django_db]


@pytest.fixture
def project(workspace, create_user):
    return Project.objects.create(
        name="ISMS", identifier="ISMS", workspace=workspace, created_by=create_user, is_page_approval_enabled=True
    )


@pytest.fixture
def role(workspace, project, create_user):
    page = Page.objects.create(name="Security officer", workspace=workspace, owned_by=create_user)
    ProjectPage.objects.create(workspace=workspace, project=project, page=page)
    return page


@pytest.fixture
def make_page(workspace, project, create_user, role):
    def make(name, html=None, source="confluence"):
        if html is None:
            html = STATUS.format(
                owner=f'<a href="/{workspace.slug}/projects/{project.id}/pages/{role.id}/">Security officer</a>'
            )
        page = Page.objects.create(name=name, workspace=workspace, owned_by=create_user, external_source=source)
        ProjectPage.objects.create(workspace=workspace, project=project, page=page)
        Page.all_objects.filter(pk=page.pk).update(description_html=html, description_binary=b"stale")
        page.refresh_from_db()
        return page

    return make


@pytest.fixture(autouse=True)
def publish():
    with mock.patch.object(live_content, "_publish") as published:
        yield published


def run(django_capture_on_commit_callbacks):
    totals = Counter()
    cursor = None
    with django_capture_on_commit_callbacks(execute=True):
        while True:
            batch = upgrade.step(cursor)
            totals.update(batch.counts)
            cursor = batch.cursor
            if cursor is None:
                return totals


def fresh(page):
    return Page.all_objects.get(pk=page.pk)


def test_is_registered_last():
    assert UPGRADES[-1] is upgrade.UPGRADE


def test_moves_the_table_into_the_metadata(make_page, role, publish, django_capture_on_commit_callbacks):
    page = make_page("Access control policy")

    totals = run(django_capture_on_commit_callbacks)

    page = fresh(page)
    assert totals[upgrade.CONVERTED] == 1
    assert page.metadata["owner"] == {"kind": "page", "id": str(role.id)}
    assert page.metadata["classification"] == "internal"
    # nothing in force yet: the approval the table recorded is kept for the baseline
    assert page.metadata["legacy"]["approved_by"] == "Roger Knecht"
    assert "<table" not in page.description_html and "Policy text" in page.description_html
    assert page.description_binary is None
    # a new generation of the document: open copies of the table are discarded, not saved back
    assert page.description_generation == 1
    publish.assert_called_once_with({"page": str(page.id), "generation": 1})
    assert PageVersion.objects.filter(page=page, metadata__classification="internal").exists()


def test_a_later_baseline_carries_the_legacy_approval_over(
    make_page, create_user, project, django_capture_on_commit_callbacks
):
    page = make_page("Access control policy")
    run(django_capture_on_commit_callbacks)

    approval = page_approval.baseline(fresh(page), project.id, create_user)

    assert approval.legacy_approved_by == "Roger Knecht"
    assert approval.baseline_version.metadata["classification"] == "internal"


def test_a_baseline_is_converted_too_so_the_page_stays_unchanged(
    make_page, create_user, project, django_capture_on_commit_callbacks
):
    page = make_page("Access control policy")
    approval = page_approval.baseline(page, project.id, create_user)
    old_baseline = approval.baseline_version
    assert not page_approval.has_unapproved_changes(fresh(page), approval)

    totals = run(django_capture_on_commit_callbacks)

    approval = PageApproval.objects.select_related("baseline_version").get(page=page)
    assert totals[upgrade.BASELINE_CONVERTED] == 1
    assert approval.baseline_version_id != old_baseline.id
    assert "<table" not in approval.baseline_version.description_html
    assert approval.baseline_version.metadata["classification"] == "internal"
    assert approval.status == PageApproval.BASELINE
    assert approval.legacy_approved_by == "Roger Knecht"
    assert not page_approval.has_unapproved_changes(fresh(page), approval)
    # the old baseline is kept, untouched, and the switch is on record
    assert "<table" in PageVersion.objects.get(pk=old_baseline.pk).description_html
    event = PageApprovalEvent.objects.get(page=page, action=PageApprovalEvent.CONVERTED)
    assert event.version_id == approval.baseline_version_id
    assert event.actor is None
    assert str(old_baseline.id) in event.comment
    # a baselined page keeps the legacy approval on the approval record, not in the metadata
    assert "legacy" not in fresh(page).metadata


def test_unapproved_changes_stay_unapproved(make_page, create_user, project, django_capture_on_commit_callbacks):
    page = make_page("Access control policy")
    approval = page_approval.baseline(page, project.id, create_user)
    Page.all_objects.filter(pk=page.pk).update(
        description_html=page.description_html.replace("Policy text", "Policy text, revised")
    )

    run(django_capture_on_commit_callbacks)

    page = fresh(page)
    approval = PageApproval.objects.select_related("baseline_version").get(pk=approval.pk)
    assert "revised" in page.description_html and "<table" not in page.description_html
    assert page_approval.has_unapproved_changes(page, approval)


def test_an_approved_page_is_skipped(make_page, create_user, project, django_capture_on_commit_callbacks):
    page = make_page("Access control policy")
    approval = PageApproval.objects.create(page=page, project=project, workspace=page.workspace)
    version = PageVersion.objects.create(
        page=page, workspace=page.workspace, owned_by=create_user, description_html=page.description_html
    )
    PageApproval.objects.filter(pk=approval.pk).update(
        status=PageApproval.APPROVED, approved_version=version, revision=1
    )

    totals = run(django_capture_on_commit_callbacks)

    assert totals[upgrade.APPROVED_SKIPPED] == 1
    assert "<table" in fresh(page).description_html
    assert fresh(page).metadata == {}


def test_an_owner_page_from_elsewhere_becomes_text(make_page, workspace, project, django_capture_on_commit_callbacks):
    missing = "3f0c1e9a-1111-4222-8333-944455556666"
    html = STATUS.format(owner=f'<a href="/x/projects/y/pages/{missing}/">Change manager</a>')
    page = make_page("Change management", html)

    run(django_capture_on_commit_callbacks)

    assert fresh(page).metadata["owner"] == {"kind": "text", "text": "Change manager"}


def test_only_confluence_pages_without_a_table_change(make_page, django_capture_on_commit_callbacks):
    native = make_page("Written here", source=None)
    plain = make_page("No table", "<p>Just text</p>")

    totals = run(django_capture_on_commit_callbacks)

    assert "<table" in fresh(native).description_html
    assert fresh(plain).description_html == "<p>Just text</p>"
    assert totals[upgrade.UNCHANGED] == 1


def test_running_again_changes_nothing(make_page, create_user, project, django_capture_on_commit_callbacks):
    page = make_page("Access control policy")
    page_approval.baseline(page, project.id, create_user)
    run(django_capture_on_commit_callbacks)
    versions = PageVersion.objects.filter(page=page).count()

    totals = run(django_capture_on_commit_callbacks)

    assert totals[upgrade.CONVERTED] == totals[upgrade.BASELINE_CONVERTED] == 0
    assert PageVersion.objects.filter(page=page).count() == versions
    assert PageApprovalEvent.objects.filter(page=page, action=PageApprovalEvent.CONVERTED).count() == 1
