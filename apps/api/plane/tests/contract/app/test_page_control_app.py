# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Managed pages and snapshots in the app API: read-only for people, see plane.utils.page_control."""

import uuid
from unittest import mock

import pytest
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from plane.db.models import Page, PageQuizKey, Project, ProjectMember, ProjectPage, User, WorkspaceMember
from plane.utils import page_quiz
from plane.utils.error_codes import ERROR_CODES

pytestmark = [pytest.mark.contract, pytest.mark.django_db]

ADMIN, MEMBER = 20, 15


def make_user(**fields):
    return User.objects.create(email=f"{uuid.uuid4().hex[:8]}@plane.so", username=uuid.uuid4().hex[:8], **fields)


def client_for(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.fixture
def project(workspace, create_user):
    project = Project.objects.create(name="Records", identifier="REC", workspace=workspace)
    ProjectMember.objects.create(workspace=workspace, project=project, member=create_user, role=ADMIN)
    return project


@pytest.fixture
def member(workspace, project):
    user = make_user()
    WorkspaceMember.objects.create(workspace=workspace, member=user, role=MEMBER)
    ProjectMember.objects.create(workspace=workspace, project=project, member=user, role=MEMBER)
    return user


@pytest.fixture
def bot(workspace, project):
    user = make_user(is_bot=True)
    WorkspaceMember.objects.create(workspace=workspace, member=user, role=MEMBER)
    ProjectMember.objects.create(workspace=workspace, project=project, member=user, role=MEMBER)
    return user


def make_page(workspace, project, owner, **fields):
    page = Page.objects.create(
        workspace=workspace, owned_by=owner, name="Register", description_html="<p>v1</p>", **fields
    )
    ProjectPage.objects.create(workspace=workspace, project=project, page=page)
    return page


@pytest.fixture
def managed(workspace, project, bot):
    return make_page(workspace, project, bot, managed_by=bot, is_locked=True, external_source="isms", external_id="r1")


@pytest.fixture
def snapshot(workspace, project, bot):
    return make_page(workspace, project, bot, is_locked=True, frozen_at=timezone.now())


def url(workspace, project, page, suffix=""):
    return f"/api/workspaces/{workspace.slug}/projects/{project.id}/pages/{page.id}/{suffix}"


class TestReadOnlyForPeople:
    def test_the_page_says_who_manages_it(self, workspace, project, member, managed, bot):
        response = client_for(member).get(url(workspace, project, managed))

        assert response.data["managed_by"] == bot.id
        assert response.data["is_locked"] is True
        assert response.data["frozen_at"] is None

    def test_the_editor_opens_it_read_only(self, workspace, project, member, managed):
        response = client_for(member).get(url(workspace, project, managed, "live-access/"))

        assert response.data["access"] == "read"

    def test_the_editor_cannot_save_it(self, workspace, project, member, managed):
        response = client_for(member).patch(
            url(workspace, project, managed, "description/"), {"description_html": "<p>by hand</p>"}, format="json"
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        managed.refresh_from_db()
        assert managed.description_html == "<p>v1</p>"

    def test_the_lock_is_checked_before_the_generation(self, workspace, project, member, managed):
        """A save of the current generation is still refused: the page is managed, not replaced."""
        response = client_for(member).patch(
            url(workspace, project, managed, "description/"),
            {"description_html": "<p>by hand</p>", "description_generation": managed.description_generation},
            format="json",
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["error_code"] == ERROR_CODES["PAGE_LOCKED"]
        managed.refresh_from_db()
        assert managed.description_html == "<p>v1</p>"

    def test_its_owner_cannot_unlock_it(self, workspace, project, member, bot):
        """A page a bot took over stays the owner's page, but the lock is the bot's."""
        managed = make_page(workspace, project, member, managed_by=bot, is_locked=True)

        response = client_for(member).delete(url(workspace, project, managed, "lock/"))

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["error_code"] == ERROR_CODES["PAGE_MANAGED"]
        managed.refresh_from_db()
        assert managed.is_locked is True

    def test_a_project_admin_releases_it(self, workspace, project, create_user, managed):
        response = client_for(create_user).delete(url(workspace, project, managed, "lock/"))

        assert response.status_code == status.HTTP_204_NO_CONTENT
        managed.refresh_from_db()
        assert (managed.is_locked, managed.managed_by_id) == (False, None)

    def test_nobody_unlocks_a_snapshot(self, workspace, project, create_user, bot, snapshot):
        for user in (create_user, bot):
            response = client_for(user).delete(url(workspace, project, snapshot, "lock/"))
            assert response.status_code == status.HTTP_400_BAD_REQUEST
            assert response.data["error_code"] == ERROR_CODES["PAGE_FROZEN"]

        snapshot.refresh_from_db()
        assert snapshot.is_locked is True

    def test_a_plain_lock_still_unlocks(self, workspace, project, member):
        page = make_page(workspace, project, member, is_locked=True)

        response = client_for(member).delete(url(workspace, project, page, "lock/"))

        assert response.status_code == status.HTTP_204_NO_CONTENT
        page.refresh_from_db()
        assert page.is_locked is False


@pytest.fixture
def copy_tasks():
    with (
        mock.patch("plane.utils.page_control.page_transaction") as page_transaction,
        mock.patch("plane.utils.page_control.copy_s3_objects_of_description_and_assets") as copy_assets,
    ):
        yield mock.Mock(page_transaction=page_transaction, copy_assets=copy_assets)


class TestDuplicate:
    def duplicate(self, user, workspace, project, page):
        response = client_for(user).post(url(workspace, project, page, "duplicate/"))
        assert response.status_code == status.HTTP_201_CREATED, response.data
        return Page.objects.get(pk=response.data["id"])

    def test_a_copy_of_a_managed_page_is_an_ordinary_page(self, workspace, project, member, managed, copy_tasks):
        copy = self.duplicate(member, workspace, project, managed)

        assert copy.name == "Register (Copy)"
        assert copy.description_html == "<p>v1</p>"
        assert (copy.managed_by_id, copy.is_locked, copy.frozen_at) == (None, False, None)
        assert (copy.external_source, copy.external_id) == (None, None)
        assert copy.owned_by_id == member.id
        assert ProjectPage.objects.filter(page=copy, project=project).exists()
        copy_tasks.page_transaction.delay.assert_called_once()
        copy_tasks.copy_assets.delay.assert_called_once()

    def test_a_copy_of_a_snapshot_can_be_edited(self, workspace, project, member, snapshot, copy_tasks):
        copy = self.duplicate(member, workspace, project, snapshot)

        assert (copy.is_locked, copy.frozen_at) == (False, None)

    def test_a_copy_of_a_locked_page_stays_locked(self, workspace, project, member, copy_tasks):
        page = make_page(workspace, project, member, is_locked=True)

        assert self.duplicate(member, workspace, project, page).is_locked is True

    def test_the_copy_keeps_its_parent(self, workspace, project, member, copy_tasks):
        parent = make_page(workspace, project, member)
        page = make_page(workspace, project, member, parent=parent)

        assert self.duplicate(member, workspace, project, page).parent_id == parent.id

    def test_the_copy_has_no_answer_key(self, workspace, project, member, copy_tasks):
        """Whoever duplicates owns the copy, so a copied key would be theirs to read."""
        page = make_page(workspace, project, member)
        page.description_html = '<quiz-block-component data-id="b"><p>I have read it.</p></quiz-block-component>'
        page.save(update_fields=["description_html"])
        page_quiz.set_key(page, project.id, member, "b", expected_users=[str(member.id)])

        copy = self.duplicate(member, workspace, project, page)

        assert PageQuizKey.objects.filter(page=page).count() == 1
        assert not PageQuizKey.objects.filter(page=copy).exists()
