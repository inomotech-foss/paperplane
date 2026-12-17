# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Acknowledgement and quiz blocks over API v1: agents read results and manage keys, and never take a quiz."""

import uuid

import pytest
from rest_framework import status
from rest_framework.test import APIClient

from plane.db.models import (
    Page,
    PageQuizAttempt,
    PageQuizKey,
    PageVersion,
    Project,
    ProjectMember,
    ProjectPage,
    User,
    WorkspaceMember,
)
from plane.db.models.api import APIToken
from plane.tests.openapi import documented
from plane.utils import page_quiz

pytestmark = [pytest.mark.contract, pytest.mark.django_db]

ADMIN, MEMBER = 20, 15

QUIZ = (
    '<quiz-block-component data-id="quiz" pass-mark="1"><p>One question.</p>'
    '<quiz-question-component data-id="q1"><p>Where may passwords be shared?</p>'
    '<quiz-option-component data-id="o1"><p>By e-mail</p></quiz-option-component>'
    '<quiz-option-component data-id="o2"><p>Only through 1Password</p></quiz-option-component>'
    "</quiz-question-component></quiz-block-component>"
)


@pytest.fixture
def project(workspace, create_user):
    project = Project.objects.create(name="ISMS", identifier="ISMS", workspace=workspace)
    ProjectMember.objects.create(workspace=workspace, project=project, member=create_user, role=ADMIN)
    return project


@pytest.fixture
def page(workspace, project, create_user):
    page = Page.objects.create(workspace=workspace, owned_by=create_user, name="Training", description_html=QUIZ)
    ProjectPage.objects.create(workspace=workspace, project=project, page=page)
    return page


@pytest.fixture
def member(workspace, project):
    user = User.objects.create(email=f"{uuid.uuid4().hex[:8]}@plane.so", username=uuid.uuid4().hex[:8])
    WorkspaceMember.objects.create(workspace=workspace, member=user, role=MEMBER)
    ProjectMember.objects.create(workspace=workspace, project=project, member=user, role=MEMBER)
    return user


@pytest.fixture
def member_client(member):
    token = APIToken.objects.create(user=member, label="agent", token=f"member-{uuid.uuid4().hex}")
    client = APIClient()
    client.credentials(HTTP_X_API_KEY=token.token)
    return client


def base(workspace, project, page):
    return f"/api/v1/workspaces/{workspace.slug}/projects/{project.id}/pages/{page.id}/quizzes/"


def attempt(page, project, user, passed=True):
    """An attempt as the app records it; API v1 has no way to make one."""
    version = PageVersion.objects.create(
        page=page, workspace=page.workspace, owned_by=user, description_html=page.description_html
    )
    return PageQuizAttempt.objects.create(
        workspace=page.workspace,
        project=project,
        page=page,
        block_id="quiz",
        kind="quiz",
        user=user,
        user_display=user.email,
        version=version,
        answers={"q1": "o2" if passed else "o1"},
        wrong=[] if passed else ["q1"],
        score=1 if passed else 0,
        total=1,
        pass_mark=1,
        passed=passed,
    )


def test_an_agent_sets_and_reads_the_key(api_key_client, workspace, project, page):
    response = api_key_client.patch(
        f"{base(workspace, project, page)}quiz/key/", {"answers": {"q1": "o2"}}, format="json"
    )

    data = documented(response, surface="v1")
    assert data["key"]["answers"] == {"q1": "o2"}
    assert data["key_complete"] is True
    assert documented(api_key_client.get(f"{base(workspace, project, page)}quiz/key/"), surface="v1") == data


def test_a_member_token_cannot_read_the_key(member_client, workspace, project, page):
    response = member_client.get(f"{base(workspace, project, page)}quiz/key/")

    assert response.status_code == status.HTTP_403_FORBIDDEN
    assert response.data["error_code"] == "NOT_A_MANAGER"
    patch = member_client.patch(f"{base(workspace, project, page)}quiz/key/", {"answers": {"q1": "o2"}}, format="json")
    assert patch.status_code == status.HTTP_403_FORBIDDEN
    assert not PageQuizKey.objects.exists()


def test_listing_the_blocks(api_key_client, member_client, workspace, project, page, member):
    page_quiz.set_key(page, project.id, page.owned_by, "quiz", answers={"q1": "o2"})
    attempt(page, project, member)

    [block] = documented(api_key_client.get(base(workspace, project, page)), surface="v1")
    assert (block["block_id"], block["kind"], block["question_count"], block["pass_mark"]) == ("quiz", "quiz", 1, 1)
    assert (block["key_complete"], block["missing"]) == (True, 1)
    assert block["current"] == 1

    [plain] = member_client.get(base(workspace, project, page)).data
    assert (plain["key_complete"], plain["current"], plain["missing"]) == (None, None, None)


def test_attempts_and_status(api_key_client, member_client, workspace, project, page, member, create_user):
    attempt(page, project, member, passed=False)
    attempt(page, project, create_user)

    data = documented(api_key_client.get(f"{base(workspace, project, page)}quiz/attempts/"), surface="v1")
    assert len(data["results"]) == 2
    own = member_client.get(f"{base(workspace, project, page)}quiz/attempts/").json()["results"]
    assert [row["user"] for row in own] == [str(member.id)]

    rows = documented(api_key_client.get(f"{base(workspace, project, page)}quiz/status/"), surface="v1")
    assert {row["user_id"]: row["status"] for row in rows} == {
        str(member.id): "missing",
        str(create_user.id): "current",
    }
    assert member_client.get(f"{base(workspace, project, page)}quiz/status/").status_code == 403


def test_the_project_feed(api_key_client, member_client, workspace, project, page, member, create_user):
    first = attempt(page, project, member)
    attempt(page, project, create_user)
    feed = f"/api/v1/workspaces/{workspace.slug}/projects/{project.id}/quiz-attempts/"

    data = documented(api_key_client.get(feed), surface="v1")
    assert len(data["results"]) == 2
    assert [row["id"] for row in api_key_client.get(f"{feed}?user_id={member.id}").json()["results"]] == [str(first.id)]
    assert api_key_client.get(f"{feed}?since=2999-01-01").json()["results"] == []
    assert api_key_client.get(f"{feed}?since=yesterday").status_code == 400
    # not a manager: only their own
    assert [row["user"] for row in member_client.get(feed).json()["results"]] == [str(member.id)]


def test_there_is_no_way_to_take_a_quiz(api_key_client, workspace, project, page):
    response = api_key_client.post(f"{base(workspace, project, page)}quiz/attempts/", {"answers": {}}, format="json")

    assert response.status_code == status.HTTP_405_METHOD_NOT_ALLOWED
    assert not PageQuizAttempt.objects.exists()


def test_a_quiz_written_without_ids_gets_them(api_key_client, workspace, project, page):
    html = (
        "<quiz-block-component><p>x</p><quiz-question-component><p>q</p>"
        "<quiz-option-component><p>a</p></quiz-option-component>"
        "<quiz-option-component><p>b</p></quiz-option-component>"
        "</quiz-question-component></quiz-block-component>"
    )

    response = api_key_client.patch(
        f"/api/v1/workspaces/{workspace.slug}/projects/{project.id}/pages/{page.id}/",
        {"description_html": html},
        format="json",
    )

    assert response.status_code == status.HTTP_200_OK, response.data
    page.refresh_from_db()
    [block] = page_quiz.parse_blocks(page.description_html)
    assert block.id and block.questions[0].id and len(block.questions[0].options) == 2


def test_a_snapshot_does_not_copy_the_key(api_key_client, workspace, project, page):
    page_quiz.set_key(page, project.id, page.owned_by, "quiz", answers={"q1": "o2"})

    response = api_key_client.post(
        f"/api/v1/workspaces/{workspace.slug}/projects/{project.id}/pages/{page.id}/snapshot/", {}, format="json"
    )

    assert response.status_code == status.HTTP_201_CREATED, response.data
    assert not PageQuizKey.objects.filter(page_id=response.data["id"]).exists()
