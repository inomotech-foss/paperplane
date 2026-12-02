# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Page metadata in the app: owner and classification are part of the page's content."""

import json
import uuid

import pytest
from rest_framework import status
from rest_framework.test import APIClient

from plane.bgtasks.page_version_task import track_page_version
from plane.db.models import (
    Page,
    PageApproval,
    PageApprover,
    PageVersion,
    Project,
    ProjectMember,
    ProjectPage,
    User,
    WorkspaceMember,
)
from plane.tests.openapi import documented

pytestmark = [pytest.mark.contract, pytest.mark.django_db]

ADMIN, MEMBER, GUEST = 20, 15, 5


def make_user(**fields):
    return User.objects.create(email=f"{uuid.uuid4().hex[:8]}@plane.so", username=uuid.uuid4().hex[:8], **fields)


def client_for(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def add_member(workspace, project, user, role):
    WorkspaceMember.objects.get_or_create(workspace=workspace, member=user, defaults={"role": role})
    ProjectMember.objects.create(workspace=workspace, project=project, member=user, role=role)
    return user


@pytest.fixture
def project(workspace, create_user):
    project = Project.objects.create(name="ISMS", identifier="ISMS", workspace=workspace, is_page_approval_enabled=True)
    ProjectMember.objects.create(workspace=workspace, project=project, member=create_user, role=ADMIN)
    return project


@pytest.fixture
def author(workspace, project):
    return add_member(workspace, project, make_user(display_name="Simon"), MEMBER)


@pytest.fixture
def approver(workspace, project):
    user = add_member(workspace, project, make_user(), MEMBER)
    PageApprover.objects.create(workspace=workspace, project=project, member=user)
    return user


def make_page(workspace, project, user, name, **fields):
    page = Page.objects.create(workspace=workspace, owned_by=user, name=name, description_html="<p>v1</p>", **fields)
    ProjectPage.objects.create(workspace=workspace, project=project, page=page)
    return page


@pytest.fixture
def page(workspace, project, author):
    return make_page(workspace, project, author, "Access control policy")


@pytest.fixture
def role_page(workspace, project, author):
    return make_page(workspace, project, author, "Security officer")


@pytest.fixture
def run_tasks(mocker):
    """Version tracking runs inline, as the worker would run it."""
    mocker.patch(
        "plane.app.views.page.metadata.track_page_version.delay",
        side_effect=lambda **kwargs: track_page_version(**kwargs),
    )


def url(workspace, project, page):
    return f"/api/workspaces/{workspace.slug}/projects/{project.id}/pages/{page.id}/metadata/"


def patch(client, workspace, project, page, body):
    return client.patch(url(workspace, project, page), body, format="json")


def approval_url(workspace, project, page, action=""):
    base = f"/api/workspaces/{workspace.slug}/projects/{project.id}/pages/{page.id}/approval/"
    return f"{base}{action}/" if action else base


def test_a_new_page_has_no_metadata(workspace, project, page, author):
    data = documented(client_for(author).get(url(workspace, project, page)))

    assert data == {"owner": None, "classification": None}


def test_owner_page_and_classification_are_resolved(workspace, project, page, role_page, author, run_tasks):
    data = documented(
        patch(
            client_for(author),
            workspace,
            project,
            page,
            {"owner": {"kind": "page", "id": str(role_page.id)}, "classification": "internal"},
        )
    )

    assert data["owner"] == {
        "kind": "page",
        "id": str(role_page.id),
        "text": "",
        "name": "Security officer",
        "is_resolved": True,
    }
    assert data["classification"] == {"code": "internal", "label": "Internal"}
    page.refresh_from_db()
    assert page.metadata == {"owner": {"kind": "page", "id": str(role_page.id)}, "classification": "internal"}


def test_a_member_owner_shows_their_name(workspace, project, page, author, run_tasks):
    data = documented(
        patch(client_for(author), workspace, project, page, {"owner": {"kind": "member", "id": str(author.id)}})
    )

    assert data["owner"]["name"] == "Simon"
    assert data["owner"]["is_resolved"] is True


def test_a_private_owner_page_is_not_named(workspace, project, page, author, approver, run_tasks):
    secret = make_page(workspace, project, approver, "Board minutes", access=Page.PRIVATE_ACCESS)

    data = documented(
        patch(client_for(author), workspace, project, page, {"owner": {"kind": "page", "id": str(secret.id)}})
    )

    assert data["owner"]["name"] != "Board minutes"
    assert data["owner"]["is_resolved"] is False


def test_null_clears_and_a_missing_field_is_kept(workspace, project, page, author, run_tasks):
    client = client_for(author)
    patch(client, workspace, project, page, {"owner": {"kind": "text", "text": "CISO"}, "classification": "public"})

    data = documented(patch(client, workspace, project, page, {"classification": None}))

    assert data["owner"]["name"] == "CISO"
    assert data["classification"] is None


@pytest.mark.parametrize(
    "body",
    [
        {"classification": "secret"},
        {"owner": {"kind": "page"}},
        {"owner": {"kind": "text", "text": "  "}},
        {"owner": {"kind": "role", "text": "CISO"}},
    ],
    ids=["unknown level", "page without id", "blank text", "unknown kind"],
)
def test_invalid_metadata_is_refused(workspace, project, page, author, body):
    response = patch(client_for(author), workspace, project, page, body)

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    page.refresh_from_db()
    assert page.metadata == {}


def test_a_locked_page_refuses_metadata(workspace, project, page, author):
    Page.objects.filter(pk=page.pk).update(is_locked=True)

    response = patch(client_for(author), workspace, project, page, {"classification": "public"})

    assert response.status_code == status.HTTP_400_BAD_REQUEST


def test_a_guest_cannot_change_metadata(workspace, project, page):
    guest = add_member(workspace, project, make_user(), GUEST)

    response = patch(client_for(guest), workspace, project, page, {"classification": "public"})

    assert response.status_code == status.HTTP_403_FORBIDDEN


def test_a_change_is_recorded_as_a_version(
    workspace, project, page, author, run_tasks, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        patch(client_for(author), workspace, project, page, {"classification": "confidential"})

    version = PageVersion.objects.get(page=page)
    assert version.metadata["classification"] == "confidential"
    assert version.description_html == "<p>v1</p>"
    assert version.owned_by == author


def test_an_unchanged_value_records_nothing(
    workspace, project, page, author, run_tasks, django_capture_on_commit_callbacks
):
    Page.objects.filter(pk=page.pk).update(metadata={"classification": "public"})

    with django_capture_on_commit_callbacks(execute=True):
        patch(client_for(author), workspace, project, page, {"classification": "public"})

    assert not PageVersion.objects.filter(page=page).exists()


def test_the_page_carries_its_metadata(workspace, project, page, author):
    Page.objects.filter(pk=page.pk).update(metadata={"classification": "internal"})

    response = client_for(author).get(f"/api/workspaces/{workspace.slug}/projects/{project.id}/pages/{page.id}/")

    assert response.json()["metadata"] == {"owner": None, "classification": "internal"}


def test_the_page_endpoint_does_not_write_metadata(workspace, project, page, author):
    client_for(author).patch(
        f"/api/workspaces/{workspace.slug}/projects/{project.id}/pages/{page.id}/",
        {"metadata": {"classification": "public"}},
        format="json",
    )

    page.refresh_from_db()
    assert page.metadata == {}


# --- approvals: metadata is content -------------------------------------------


def test_submit_and_approve_carry_the_metadata(workspace, project, page, author, approver, run_tasks):
    patch(client_for(author), workspace, project, page, {"classification": "internal"})
    client_for(author).post(approval_url(workspace, project, page, "submit"), {}, format="json")

    data = documented(client_for(approver).post(approval_url(workspace, project, page, "approve"), {}, format="json"))

    assert PageApproval.objects.get(page=page).approved_version.metadata == {
        "owner": None,
        "classification": "internal",
    }
    assert data["has_unapproved_changes"] is False


def test_changing_the_classification_needs_a_new_approval(workspace, project, page, author, approver, run_tasks):
    client_for(author).post(approval_url(workspace, project, page, "submit"), {}, format="json")
    client_for(approver).post(approval_url(workspace, project, page, "approve"), {}, format="json")

    patch(client_for(author), workspace, project, page, {"classification": "public"})

    status_data = documented(client_for(author).get(approval_url(workspace, project, page)))
    assert status_data["has_unapproved_changes"] is True
    resubmit = client_for(author).post(approval_url(workspace, project, page, "submit"), {}, format="json")
    assert resubmit.status_code == status.HTTP_200_OK
    [row] = documented(
        client_for(author).get(f"/api/workspaces/{workspace.slug}/projects/{project.id}/page-approvals/")
    )
    assert row["has_unapproved_changes"] is True


def test_the_register_lists_owner_and_classification(workspace, project, page, role_page, author, approver, run_tasks):
    patch(
        client_for(author),
        workspace,
        project,
        page,
        {"owner": {"kind": "page", "id": str(role_page.id)}, "classification": "confidential"},
    )
    client_for(author).post(approval_url(workspace, project, page, "submit"), {}, format="json")
    client_for(approver).post(approval_url(workspace, project, page, "approve"), {}, format="json")

    rows = documented(client_for(author).get(f"/api/workspaces/{workspace.slug}/projects/{project.id}/page-approvals/"))

    row = next(row for row in rows if row["page"] == str(page.id))
    assert row["document_owner"] == {"kind": "page", "id": str(role_page.id)}
    assert row["document_owner_name"] == "Security officer"
    assert (row["classification"], row["classification_label"]) == ("confidential", "Confidential")
    # stored owner and classification equal the approved version's
    assert row["has_unapproved_changes"] is False


def test_a_version_from_before_metadata_matches_a_page_without_it(workspace, project, page, author, approver):
    client_for(author).post(approval_url(workspace, project, page, "submit"), {}, format="json")
    client_for(approver).post(approval_url(workspace, project, page, "approve"), {}, format="json")
    # an older version row has no metadata at all; the page has explicit nulls
    PageVersion.objects.filter(page=page).update(metadata={})
    Page.objects.filter(pk=page.pk).update(metadata={"owner": None, "classification": None})

    data = client_for(author).get(approval_url(workspace, project, page)).json()
    rows = client_for(author).get(f"/api/workspaces/{workspace.slug}/projects/{project.id}/page-approvals/").json()

    assert data["has_unapproved_changes"] is False
    assert next(row for row in rows if row["page"] == str(page.id))["has_unapproved_changes"] is False


def test_versions_return_their_metadata(
    workspace, project, page, author, run_tasks, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        patch(client_for(author), workspace, project, page, {"owner": {"kind": "text", "text": "CISO"}})
    version = PageVersion.objects.get(page=page)

    data = (
        client_for(author)
        .get(f"/api/workspaces/{workspace.slug}/projects/{project.id}/pages/{page.id}/versions/{version.id}/")
        .json()
    )

    assert data["metadata"]["owner"] == {"kind": "text", "text": "CISO"}
    assert data["metadata_display"]["owner"]["name"] == "CISO"


def test_track_page_version_records_a_metadata_change(workspace, page, author):
    before = json.dumps({"description_html": page.description_html, "metadata": {}})
    Page.objects.filter(pk=page.pk).update(metadata={"classification": "internal"})

    track_page_version(str(page.id), before, author.id)

    assert PageVersion.objects.get(page=page).metadata == {"classification": "internal"}
