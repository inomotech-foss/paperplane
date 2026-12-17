# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Acknowledgement and quiz blocks in the app: who may take them, how they are marked, and who sees what."""

import json
import uuid

import pytest
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from plane.bgtasks.deletion_task import soft_delete_related_objects
from plane.bgtasks.page_version_task import track_page_version
from plane.db.models import (
    Page,
    PageApprover,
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
from plane.utils import page_approval

pytestmark = [pytest.mark.contract, pytest.mark.django_db]

ADMIN, MEMBER, GUEST = 20, 15, 5


def make_user(**fields):
    return User.objects.create(
        email=f"{uuid.uuid4().hex[:8]}@plane.so", username=uuid.uuid4().hex[:8], first_name="Pat", **fields
    )


def client_for(user, token=None):
    client = APIClient()
    client.force_authenticate(user=user, token=token)
    return client


def add_member(workspace, project, user, role):
    WorkspaceMember.objects.get_or_create(workspace=workspace, member=user, defaults={"role": role})
    ProjectMember.objects.create(workspace=workspace, project=project, member=user, role=role)
    return user


def option(option_id):
    return f'<quiz-option-component data-id="{option_id}"><p>{option_id}</p></quiz-option-component>'


def question(number):
    options = "".join(option(f"q{number}{letter}") for letter in "abcd")
    return f'<quiz-question-component data-id="q{number}"><p>Question {number}</p>{options}</quiz-question-component>'


QUIZ = (
    '<p>Training</p><quiz-block-component data-id="quiz" pass-mark="8"><p>Answer all ten.</p>'
    + "".join(question(n) for n in range(1, 11))
    + "</quiz-block-component>"
)
ACK = '<p>Policy</p><quiz-block-component data-id="ack"><p>I have read and understood it.</p></quiz-block-component>'
KEY = {f"q{n}": f"q{n}a" for n in range(1, 11)}


def answers(wrong=0):
    return {f"q{n}": (f"q{n}b" if n <= wrong else f"q{n}a") for n in range(1, 11)}


@pytest.fixture
def project(workspace, create_user):
    project = Project.objects.create(name="ISMS", identifier="ISMS", workspace=workspace)
    ProjectMember.objects.create(workspace=workspace, project=project, member=create_user, role=ADMIN)
    return project


@pytest.fixture
def author(workspace, project):
    return add_member(workspace, project, make_user(), MEMBER)


@pytest.fixture
def reader(workspace, project):
    return add_member(workspace, project, make_user(), MEMBER)


@pytest.fixture
def approver(workspace, project):
    user = add_member(workspace, project, make_user(), MEMBER)
    PageApprover.objects.create(workspace=workspace, project=project, member=user)
    return user


def make_page(workspace, project, owner, html, **fields):
    page = Page.objects.create(workspace=workspace, owned_by=owner, name="Training", description_html=html, **fields)
    ProjectPage.objects.create(workspace=workspace, project=project, page=page)
    return page


@pytest.fixture
def quiz_page(workspace, project, author):
    return make_page(workspace, project, author, QUIZ)


@pytest.fixture
def ack_page(workspace, project, author):
    return make_page(workspace, project, author, ACK)


def url(workspace, project, page, block_id, suffix=""):
    return f"/api/workspaces/{workspace.slug}/projects/{project.id}/pages/{page.id}/quizzes/{block_id}/{suffix}"


def set_key(user, workspace, project, page, block_id="quiz", **body):
    return client_for(user).put(url(workspace, project, page, block_id, "key/"), body, format="json")


def take(user, workspace, project, page, block_id="quiz", token=None, **body):
    return client_for(user, token).post(url(workspace, project, page, block_id, "attempts/"), body, format="json")


def edit(page, user, html):
    old = page.description_html
    page.description_html = html
    page.save()
    track_page_version(page_id=str(page.id), existing_instance=json.dumps({"description_html": old}), user_id=user.id)


def enable_approvals(project):
    Project.objects.filter(pk=project.id).update(is_page_approval_enabled=True)


def approve(workspace, project, page, author, approver, **body):
    page_approval.submit(page, project.id, author)
    response = client_for(approver).post(
        f"/api/workspaces/{workspace.slug}/projects/{project.id}/pages/{page.id}/approval/approve/",
        body,
        format="json",
    )
    assert response.status_code == status.HTTP_200_OK, response.data
    return page_approval.approval_for(page, project.id).approved_version


# --- confirming and marking ---------------------------------------------------


def test_a_member_confirms_an_acknowledgement(workspace, project, ack_page, reader):
    data = documented(take(reader, workspace, project, ack_page, "ack"), status=201)

    attempt = PageQuizAttempt.objects.get()
    assert (data["kind"], data["passed"], data["score"]) == ("acknowledgement", True, None)
    assert attempt.user == reader and reader.email in attempt.user_display
    # without approvals the attempt names a version that holds the body as it is now
    assert attempt.version.description_html == ACK
    assert (attempt.in_force_kind, attempt.revision) == ("", None)


def test_a_quiz_is_marked_on_the_server(workspace, project, quiz_page, author, reader):
    documented(set_key(author, workspace, project, quiz_page, answers=KEY))

    passed = documented(take(reader, workspace, project, quiz_page, answers=answers(wrong=2)), status=201)
    failed = documented(take(reader, workspace, project, quiz_page, answers=answers(wrong=3)), status=201)

    assert (passed["score"], passed["total"], passed["pass_mark"], passed["passed"]) == (8, 10, 8, True)
    assert passed["wrong"] == ["q1", "q2"]
    assert (failed["score"], failed["passed"]) == (7, False)
    # the reply says which questions were wrong, never which option was right
    assert "q1a" not in json.dumps(failed["wrong"])
    assert set(failed) == set(passed)
    assert "key" not in failed
    assert PageQuizAttempt.objects.filter(page=quiz_page).count() == 2


def test_an_incomplete_key_refuses_attempts(workspace, project, quiz_page, author, reader):
    set_key(author, workspace, project, quiz_page, answers={"q1": "q1a"})

    response = take(reader, workspace, project, quiz_page, answers=answers())

    assert response.status_code == status.HTTP_409_CONFLICT
    assert response.data["error_code"] == "KEY_INCOMPLETE"


def test_unanswered_questions_are_refused(workspace, project, quiz_page, author, reader):
    set_key(author, workspace, project, quiz_page, answers=KEY)
    given = answers()
    del given["q10"]

    response = take(reader, workspace, project, quiz_page, answers=given)

    assert response.data["error_code"] == "ANSWERS_INCOMPLETE"
    assert not PageQuizAttempt.objects.exists()


def test_a_token_cannot_confirm_for_a_person(workspace, project, ack_page, reader):
    token = APIToken.objects.create(user=reader, label="agent", token="reader-api-key-123")

    response = take(reader, workspace, project, ack_page, "ack", token=token)

    assert response.status_code == status.HTTP_403_FORBIDDEN
    assert response.data["error_code"] == "HUMAN_SESSION_REQUIRED"


def test_a_guest_cannot_confirm(workspace, project, author):
    Project.objects.filter(pk=project.id).update(guest_view_all_features=True)
    guest = add_member(workspace, project, make_user(), GUEST)
    # a guest's own page, so the page permission lets them through and the quiz rule decides
    page = make_page(workspace, project, guest, ACK)

    response = take(guest, workspace, project, page, "ack")

    assert response.status_code == status.HTTP_403_FORBIDDEN
    assert response.data["error_code"] == "NOT_A_PARTICIPANT"


@pytest.mark.parametrize(
    ("fields", "code"),
    [
        ({"frozen_at": timezone.now(), "is_locked": True}, "PAGE_FROZEN"),
        ({"archived_at": timezone.now()}, "PAGE_ARCHIVED"),
    ],
    ids=["snapshot", "archived"],
)
def test_snapshots_and_archived_pages_take_no_attempts(workspace, project, author, reader, fields, code):
    page = make_page(workspace, project, author, ACK, **fields)

    response = take(reader, workspace, project, page, "ack")

    assert response.data["error_code"] == code


def test_an_unknown_block_is_not_found(workspace, project, ack_page, reader):
    response = take(reader, workspace, project, ack_page, "nope")

    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.data["error_code"] == "NOT_A_QUIZ_BLOCK"


# --- versions and approvals ---------------------------------------------------


def test_with_approvals_attempts_go_to_the_version_in_force(workspace, project, quiz_page, author, reader, approver):
    enable_approvals(project)
    set_key(author, workspace, project, quiz_page, answers=KEY)

    nothing = take(reader, workspace, project, quiz_page, answers=answers())
    assert (nothing.status_code, nothing.data["error_code"]) == (409, "VERSION_NOT_IN_FORCE")

    in_force = approve(workspace, project, quiz_page, author, approver)
    edit(quiz_page, author, QUIZ.replace("Question 1<", "Question one<"))
    draft = PageVersion.objects.filter(page=quiz_page).order_by("-last_saved_at").first()

    stale = take(reader, workspace, project, quiz_page, version_id=str(draft.id), answers=answers())
    assert stale.data["error_code"] == "VERSION_NOT_IN_FORCE"

    data = documented(
        take(reader, workspace, project, quiz_page, version_id=str(in_force.id), answers=answers()), status=201
    )
    assert (data["version"], data["in_force_kind"], data["revision"]) == (str(in_force.id), "approved", 1)


def test_a_new_approval_makes_confirmations_outdated_unless_editorial(
    workspace, project, ack_page, author, reader, approver, create_user
):
    enable_approvals(project)
    approve(workspace, project, ack_page, author, approver)
    take(reader, workspace, project, ack_page, "ack")

    def status_of(user):
        rows = client_for(create_user).get(url(workspace, project, ack_page, "ack", "status/")).data
        return next(row for row in rows if row["user_id"] == str(user.id))

    assert status_of(reader)["status"] == "current"

    edit(ack_page, author, ACK.replace("Policy", "Policy (typo fixed)"))
    approve(workspace, project, ack_page, author, approver, editorial=True)
    assert status_of(reader)["status"] == "current"

    edit(ack_page, author, ACK.replace("Policy", "Policy, new duties"))
    approve(workspace, project, ack_page, author, approver)
    row = status_of(reader)
    assert (row["status"], row["confirmed_revision"]) == ("outdated", 1)
    assert status_of(author)["status"] == "missing"


def test_a_version_with_attempts_is_never_rewritten(workspace, project, ack_page, reader):
    take(reader, workspace, project, ack_page, "ack")
    version = PageQuizAttempt.objects.get().version

    assert version.id in page_approval.frozen_version_ids(ack_page.id)
    # the reader edits right away: version tracking would otherwise coalesce into the reader's version
    edit(ack_page, reader, "<p>changed</p>")

    version.refresh_from_db()
    assert version.description_html == ACK
    assert PageVersion.objects.filter(page=ack_page).count() == 2


def test_status_without_approvals_follows_the_body(workspace, project, ack_page, author, reader, create_user):
    take(reader, workspace, project, ack_page, "ack")
    status_url = url(workspace, project, ack_page, "ack", "status/")

    rows = documented(client_for(create_user).get(status_url))
    assert {row["user_id"]: row["status"] for row in rows}[str(reader.id)] == "current"

    edit(ack_page, author, ACK.replace("Policy", "Policy v2"))
    rows = client_for(create_user).get(status_url).data
    assert {row["user_id"]: row["status"] for row in rows}[str(reader.id)] == "outdated"


# --- managers and the key -----------------------------------------------------


def test_only_managers_read_and_write_the_key(workspace, project, quiz_page, author, reader, approver, create_user):
    assert set_key(reader, workspace, project, quiz_page, answers=KEY).status_code == status.HTTP_403_FORBIDDEN
    reader_get = client_for(reader).get(url(workspace, project, quiz_page, "quiz", "key/"))
    assert (reader_get.status_code, reader_get.data["error_code"]) == (403, "NOT_A_MANAGER")

    for manager in (author, create_user, approver):
        assert set_key(manager, workspace, project, quiz_page, answers=KEY).status_code == status.HTTP_200_OK
    data = documented(client_for(approver).get(url(workspace, project, quiz_page, "quiz", "key/") + "?history=true"))
    assert data["key"]["answers"] == KEY
    assert data["key"]["revision"] == 3
    assert data["key_complete"] is True
    assert [item["revision"] for item in data["history"]] == [3, 2, 1]


def test_the_settings_keep_what_a_save_leaves_out(workspace, project, quiz_page, author, reader):
    set_key(author, workspace, project, quiz_page, answers=KEY)
    set_key(author, workspace, project, quiz_page, expected_users=[str(reader.id)])

    key = PageQuizKey.objects.filter(page=quiz_page).order_by("-revision").first()
    assert (key.revision, key.answers, key.expected_users) == (2, KEY, [str(reader.id)])


def test_a_key_must_name_options_of_the_block(workspace, project, quiz_page, author):
    response = set_key(author, workspace, project, quiz_page, answers={"q1": "q2a"})

    assert response.data["error_code"] == "INVALID_ANSWERS"
    assert not PageQuizKey.objects.exists()


def test_expected_people_must_be_members(workspace, project, quiz_page, author):
    response = set_key(author, workspace, project, quiz_page, expected_users=[str(make_user().id)])

    assert response.data["error_code"] == "INVALID_EXPECTED_USERS"


def test_the_document_owner_in_the_metadata_is_not_a_manager(workspace, project, quiz_page, reader):
    quiz_page.metadata = {"content": {"owner": {"kind": "member", "id": str(reader.id)}}}
    quiz_page.save(update_fields=["metadata"])

    assert set_key(reader, workspace, project, quiz_page, answers=KEY).status_code == status.HTTP_403_FORBIDDEN


def test_attempts_and_status_by_role(workspace, project, ack_page, author, reader, create_user):
    take(reader, workspace, project, ack_page, "ack")
    take(author, workspace, project, ack_page, "ack")

    own = documented(client_for(reader).get(url(workspace, project, ack_page, "ack", "attempts/")))
    everyone = client_for(author).get(url(workspace, project, ack_page, "ack", "attempts/")).data
    assert [row["user"] for row in own["results"]] == [str(reader.id)]
    assert len(everyone["results"]) == 2
    assert client_for(reader).get(url(workspace, project, ack_page, "ack", "status/")).status_code == 403

    rows = client_for(author).get(url(workspace, project, ack_page, "ack", "status/")).data
    assert {row["user_id"]: row["status"] for row in rows} == {
        str(create_user.id): "missing",
        str(author.id): "current",
        str(reader.id): "current",
    }


def test_expected_people_narrow_the_status(workspace, project, ack_page, author, reader):
    set_key(author, workspace, project, ack_page, "ack", expected_users=[str(reader.id)])

    rows = client_for(author).get(url(workspace, project, ack_page, "ack", "status/")).data

    assert [(row["user_id"], row["status"]) for row in rows] == [(str(reader.id), "missing")]


def test_the_block_state_for_a_reader(workspace, project, quiz_page, author, reader):
    set_key(author, workspace, project, quiz_page, answers=KEY)
    take(reader, workspace, project, quiz_page, answers=answers(wrong=5))

    data = documented(client_for(reader).get(url(workspace, project, quiz_page, "quiz")))

    assert (data["kind"], data["question_count"], data["pass_mark"]) == ("quiz", 10, 8)
    assert (data["can_take"], data["can_manage"], data["key_complete"]) == (True, False, None)
    assert data["my_status"]["status"] == "missing"
    assert data["my_last_attempt"]["score"] == 5


def test_the_key_never_leaves_the_key_endpoints(workspace, project, quiz_page, author, reader):
    set_key(author, workspace, project, quiz_page, answers=KEY)
    # every answer wrong, so the reader's own answers never pair a question with its right option
    take(reader, workspace, project, quiz_page, answers=answers(wrong=10))
    base = f"/api/workspaces/{workspace.slug}/projects/{project.id}/pages/{quiz_page.id}"
    version = PageQuizAttempt.objects.get().version

    responses = [
        client_for(reader).get(f"{base}/"),
        client_for(reader).get(f"{base}/versions/"),
        client_for(reader).get(f"{base}/versions/{version.id}/"),
        client_for(reader).get(url(workspace, project, quiz_page, "quiz")),
        client_for(reader).get(url(workspace, project, quiz_page, "quiz", "attempts/")),
        client_for(reader).get(f"/api/workspaces/{workspace.slug}/page-query/?kind=acknowledgement-report"),
    ]

    for response in responses:
        assert response.status_code == status.HTTP_200_OK, response.data
        body = json.dumps(response.data, default=str)
        # the key pairs each question with its right option, "a"; no reader's response does
        assert not any(f'"{question}": "{right}"' in body for question, right in KEY.items())
    for stored in (quiz_page.description_html, version.description_html):
        assert stored == QUIZ


def test_attempts_go_with_the_page_and_come_back_with_it(workspace, project, ack_page, reader):
    take(reader, workspace, project, ack_page, "ack")

    ack_page.delete()
    soft_delete_related_objects("db", "page", ack_page.id)

    assert not PageQuizAttempt.objects.exists()
    assert PageQuizAttempt.all_objects.get().deleted_at is not None


def test_attempts_cannot_be_changed(workspace, project, ack_page, reader):
    take(reader, workspace, project, ack_page, "ack")
    attempt = PageQuizAttempt.objects.get()

    attempt.passed = False
    with pytest.raises(ValueError):
        attempt.save()
    with pytest.raises(ValueError):
        attempt.delete()
