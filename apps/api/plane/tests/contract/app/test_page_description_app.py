# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import base64
import uuid

import pytest
from rest_framework import status

from plane.db.models import Page, Project, ProjectMember, ProjectPage
from plane.utils import live_content
from plane.utils.live_content import GENERATION_HEADER, replaced_description

pytestmark = [pytest.mark.contract, pytest.mark.django_db]


@pytest.fixture(autouse=True)
def no_tasks(mocker):
    mocker.patch("plane.app.views.page.base.page_transaction.delay")
    mocker.patch("plane.app.views.page.base.track_page_version.delay")


@pytest.fixture
def page(workspace, create_user):
    project = Project.objects.create(name="Docs", identifier="DOCS", workspace=workspace, created_by=create_user)
    ProjectMember.objects.create(project=project, member=create_user, role=20)
    page = Page.objects.create(name="Notes", workspace=workspace, owned_by=create_user, description_html="<p></p>")
    ProjectPage.objects.create(page=page, project=project, workspace=workspace)
    return page


def test_saving_keeps_the_mention_author(session_client, workspace, page, create_user):
    # The live server saves through this endpoint; the author credits page mention notifications.
    html = (
        f'<p><mention-component id="{uuid.uuid4()}" entity_identifier="{uuid.uuid4()}" '
        f'entity_name="user_mention" author="{create_user.id}"></mention-component></p>'
    )
    project_id = ProjectPage.objects.get(page=page).project_id

    response = session_client.patch(
        f"/api/workspaces/{workspace.slug}/projects/{project_id}/pages/{page.id}/description/",
        {"description_html": html},
        format="json",
    )

    assert response.status_code == status.HTTP_200_OK, response.data
    page.refresh_from_db()
    assert f'author="{create_user.id}"' in page.description_html


def description_url(workspace, page):
    project_id = ProjectPage.objects.get(page=page).project_id
    return f"/api/workspaces/{workspace.slug}/projects/{project_id}/pages/{page.id}/description/"


def replace_body(page, html):
    """A body written outside the editor, as the public API and the data upgrades write it."""
    Page.all_objects.filter(pk=page.pk).update(description_html=html, **replaced_description())
    page.refresh_from_db()


def test_the_binary_carries_its_generation(session_client, workspace, page):
    page.description_binary = b"yjs state"
    page.save()

    response = session_client.get(description_url(workspace, page))

    assert response.status_code == status.HTTP_200_OK
    assert b"".join(response.streaming_content) == b"yjs state"
    assert response[GENERATION_HEADER] == "0"

    replace_body(page, "<p>Replaced</p>")
    response = session_client.get(description_url(workspace, page))
    assert b"".join(response.streaming_content) == b""
    assert response[GENERATION_HEADER] == "1"


def test_a_save_of_the_current_generation_is_taken(session_client, workspace, page):
    replace_body(page, "<p>Replaced</p>")

    response = session_client.patch(
        description_url(workspace, page),
        {"description_html": "<p>Edited after the replace</p>", "description_generation": 1},
        format="json",
    )

    assert response.status_code == status.HTTP_200_OK, response.data
    page.refresh_from_db()
    assert page.description_html == "<p>Edited after the replace</p>"
    assert page.description_generation == 1


def test_a_save_of_a_replaced_body_is_refused(session_client, workspace, page):
    # The live server or a browser still holds the body from before the replace, and saves it.
    page.description_html = "<p>Old body</p>"
    page.description_binary = b"old yjs state"
    page.save()
    replace_body(page, "<p>New body</p>")

    response = session_client.patch(
        description_url(workspace, page),
        {
            "description_html": "<p>Old body</p>",
            "description_binary": base64.b64encode(b"old yjs state").decode(),
            "description_generation": 0,
        },
        format="json",
    )

    assert response.status_code == status.HTTP_409_CONFLICT
    assert response.data["description_generation"] == 1
    assert response.data["error_message"] == "PAGE_DESCRIPTION_REPLACED"
    page.refresh_from_db()
    assert page.description_html == "<p>New body</p>"
    assert page.description_binary is None


def test_a_refused_save_queues_no_version(session_client, workspace, page, mocker):
    track = mocker.patch("plane.app.views.page.base.track_page_version.delay")
    replace_body(page, "<p>New body</p>")

    session_client.patch(
        description_url(workspace, page),
        {"description_html": "<p>Old body</p>", "description_generation": 0},
        format="json",
    )

    track.assert_not_called()


def test_live_access_reports_the_generation(session_client, workspace, page):
    project_id = ProjectPage.objects.get(page=page).project_id
    url = f"/api/workspaces/{workspace.slug}/projects/{project_id}/pages/{page.id}/live-access/"
    replace_body(page, "<p>Replaced</p>")

    response = session_client.get(url)

    assert response.data == {"access": "edit", "generation": 1}


def test_html_through_the_page_endpoint_starts_a_new_generation(
    session_client, workspace, page, mocker, django_capture_on_commit_callbacks
):
    publish = mocker.patch.object(live_content, "_publish")
    page.description_binary = b"yjs state"
    page.save()
    project_id = ProjectPage.objects.get(page=page).project_id

    with django_capture_on_commit_callbacks(execute=True):
        response = session_client.patch(
            f"/api/workspaces/{workspace.slug}/projects/{project_id}/pages/{page.id}/",
            {"description_html": "<p>Written without the editor</p>"},
            format="json",
        )

    assert response.status_code == status.HTTP_200_OK, response.data
    page.refresh_from_db()
    assert page.description_html == "<p>Written without the editor</p>"
    assert page.description_binary is None
    assert page.description_generation == 1
    publish.assert_called_once_with({"page": str(page.id), "generation": 1})
