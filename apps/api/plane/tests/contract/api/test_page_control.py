# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Managed pages and snapshots through API v1, see plane.utils.page_control."""

from unittest import mock

import pytest
from rest_framework import status
from rest_framework.test import APIClient

from plane.db.models import (
    APIToken,
    Page,
    PageVersion,
    Project,
    ProjectMember,
    ProjectPage,
    User,
    WorkspaceMember,
)
from plane.utils import live_content
from plane.utils.error_codes import ERROR_CODES

pytestmark = [pytest.mark.contract, pytest.mark.django_db]


@pytest.fixture
def project(workspace, create_user):
    project = Project.objects.create(name="ISMS Records", identifier="REC", workspace=workspace, created_by=create_user)
    ProjectMember.objects.create(project=project, member=create_user, role=20, is_active=True)
    return project


@pytest.fixture
def bot(workspace, project, create_bot_user):
    WorkspaceMember.objects.create(workspace=workspace, member=create_bot_user, role=15)
    ProjectMember.objects.create(project=project, member=create_bot_user, role=15, is_active=True)
    return create_bot_user


def _client(user, token):
    APIToken.objects.create(user=user, label=token, token=token, user_type=1 if user.is_bot else 0)
    client = APIClient()
    client.credentials(HTTP_X_API_KEY=token)
    return client


@pytest.fixture
def bot_client(bot):
    return _client(bot, "bot-token")


@pytest.fixture
def other_bot_client(workspace, project, db):
    other = User.objects.create(email="other-bot@plane.so", username="other_bot", is_bot=True)
    WorkspaceMember.objects.create(workspace=workspace, member=other, role=15)
    ProjectMember.objects.create(project=project, member=other, role=15, is_active=True)
    return _client(other, "other-bot-token")


@pytest.fixture
def tasks():
    with (
        mock.patch("plane.api.views.page.page_transaction") as page_transaction,
        mock.patch("plane.api.views.page.track_page_version"),
        mock.patch("plane.utils.page_control.page_transaction") as copy_transaction,
        mock.patch("plane.utils.page_control.track_page_version") as copy_version,
        mock.patch("plane.utils.page_control.copy_s3_objects_of_description_and_assets") as copy_assets,
    ):
        yield mock.Mock(
            page_transaction=page_transaction,
            copy_transaction=copy_transaction,
            copy_version=copy_version,
            copy_assets=copy_assets,
        )


def pages_url(workspace, project):
    return f"/api/v1/workspaces/{workspace.slug}/projects/{project.id}/pages/"


def page_url(workspace, project, page):
    return f"{pages_url(workspace, project)}{page.id}/"


@pytest.fixture
def managed(bot_client, workspace, project, tasks):
    response = bot_client.post(
        pages_url(workspace, project),
        {
            "name": "Privileged access register",
            "description_html": "<p>v1</p>",
            "external_source": "isms-compiler",
            "external_id": "privileged-access",
            "managed": True,
        },
        format="json",
    )
    assert response.status_code == status.HTTP_201_CREATED, response.data
    return Page.objects.get(pk=response.data["id"])


class TestManagedPages:
    def test_a_bot_creates_a_managed_page(self, managed, bot, tasks):
        assert managed.managed_by_id == bot.id
        assert managed.is_locked is True
        # a page created through the API is indexed like one created in the app
        tasks.page_transaction.delay.assert_called_once()

    def test_the_page_says_who_manages_it(self, bot_client, managed, bot, workspace, project):
        response = bot_client.get(page_url(workspace, project, managed))

        assert response.data["managed_by"] == bot.id
        assert response.data["is_locked"] is True
        assert response.data["frozen_at"] is None
        assert "managed" not in response.data

    def test_its_bot_writes_the_body(self, bot_client, managed, workspace, project, tasks):
        response = bot_client.patch(
            page_url(workspace, project, managed),
            {"description_html": "<p>v2</p>", "classification": "confidential"},
            format="json",
        )

        assert response.status_code == status.HTTP_200_OK, response.data
        managed.refresh_from_db()
        assert managed.description_html == "<p>v2</p>"
        assert managed.metadata["classification"] == "confidential"
        assert managed.is_locked is True

    def test_a_person_cannot_write_it(self, api_key_client, managed, workspace, project):
        response = api_key_client.patch(
            page_url(workspace, project, managed), {"description_html": "<p>by hand</p>"}, format="json"
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["error_code"] == ERROR_CODES["PAGE_MANAGED"]
        managed.refresh_from_db()
        assert managed.description_html == "<p>v1</p>"

    def test_another_bot_cannot_write_or_take_it(self, other_bot_client, managed, workspace, project):
        for change in ({"description_html": "<p>x</p>"}, {"managed": True}):
            response = other_bot_client.patch(page_url(workspace, project, managed), change, format="json")
            assert response.status_code == status.HTTP_400_BAD_REQUEST

        managed.refresh_from_db()
        assert managed.description_html == "<p>v1</p>"

    def test_its_bot_writing_the_body_starts_a_new_generation(
        self, bot_client, managed, workspace, project, tasks, django_capture_on_commit_callbacks
    ):
        """The lock keeps people out, not the live editor's copies: open documents must still be dropped."""
        Page.objects.filter(pk=managed.pk).update(description_binary=b"stale yjs state")
        redis = mock.Mock()
        with (
            mock.patch.object(live_content, "_redis", return_value=redis),
            django_capture_on_commit_callbacks(execute=True),
        ):
            response = bot_client.patch(
                page_url(workspace, project, managed), {"description_html": "<p>v2</p>"}, format="json"
            )

        assert response.status_code == status.HTTP_200_OK, response.data
        managed.refresh_from_db()
        assert managed.description_generation == 1
        assert managed.description_binary is None
        redis.publish.assert_called_once()

    def test_a_refused_write_keeps_the_generation(self, api_key_client, managed, workspace, project):
        redis = mock.Mock()
        with mock.patch.object(live_content, "_redis", return_value=redis):
            response = api_key_client.patch(
                page_url(workspace, project, managed), {"description_html": "<p>by hand</p>"}, format="json"
            )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        managed.refresh_from_db()
        assert managed.description_generation == 0
        redis.publish.assert_not_called()

    def test_a_person_can_still_move_it(self, api_key_client, managed, workspace, project, create_user, tasks):
        parent = Page.objects.create(name="Records", workspace=workspace, owned_by=create_user)
        ProjectPage.objects.create(workspace=workspace, project=project, page=parent)

        response = api_key_client.patch(
            page_url(workspace, project, managed), {"parent": str(parent.id)}, format="json"
        )

        assert response.status_code == status.HTTP_200_OK

    def test_its_bot_cannot_unlock_it_without_releasing_it(self, bot_client, managed, workspace, project, tasks):
        response = bot_client.patch(page_url(workspace, project, managed), {"is_locked": False}, format="json")

        assert response.status_code == status.HTTP_200_OK
        managed.refresh_from_db()
        assert managed.is_locked is True

    def test_its_bot_releases_it(self, bot_client, managed, workspace, project, tasks):
        response = bot_client.patch(page_url(workspace, project, managed), {"managed": False}, format="json")

        assert response.status_code == status.HTTP_200_OK
        managed.refresh_from_db()
        assert managed.managed_by_id is None
        assert managed.is_locked is False

    def test_a_bot_takes_over_an_existing_page(self, bot_client, bot, workspace, project, create_user, tasks):
        page = Page.objects.create(name="Register", workspace=workspace, owned_by=create_user)
        ProjectPage.objects.create(workspace=workspace, project=project, page=page)

        response = bot_client.patch(page_url(workspace, project, page), {"managed": True}, format="json")

        assert response.status_code == status.HTTP_200_OK
        page.refresh_from_db()
        assert (page.managed_by_id, page.is_locked) == (bot.id, True)

    def test_only_a_bot_manages_a_page(self, api_key_client, workspace, project, tasks):
        response = api_key_client.post(
            pages_url(workspace, project),
            {"name": "Mine", "description_html": "<p></p>", "managed": True},
            format="json",
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["error_code"] == ERROR_CODES["PAGE_MANAGED"]
        assert not Page.objects.filter(name="Mine").exists()

    def test_only_its_bot_adds_versions(self, api_key_client, bot_client, managed, workspace, project):
        url = f"{page_url(workspace, project, managed)}versions/"
        version = {"description_html": "<p>old</p>"}

        assert api_key_client.post(url, version, format="json").status_code == status.HTTP_400_BAD_REQUEST
        assert bot_client.post(url, version, format="json").status_code == status.HTTP_201_CREATED


class TestSnapshots:
    def snapshot(self, client, workspace, project, page, **data):
        return client.post(f"{page_url(workspace, project, page)}snapshot/", data, format="json")

    def test_copies_the_page_under_it_and_freezes_the_copy(self, bot_client, bot, managed, workspace, project, tasks):
        Page.objects.filter(pk=managed.pk).update(metadata={"classification": "confidential"})

        response = self.snapshot(bot_client, workspace, project, managed, label="Management review 2026")

        assert response.status_code == status.HTTP_201_CREATED, response.data
        snapshot = Page.objects.get(pk=response.data["id"])
        assert snapshot.name == "Privileged access register - Snapshot Management review 2026"
        assert snapshot.parent_id == managed.id
        assert snapshot.description_html == "<p>v1</p>"
        assert snapshot.metadata == {"classification": "confidential"}
        assert snapshot.is_locked is True
        assert snapshot.frozen_at is not None
        assert response.data["frozen_at"] is not None
        # the copy is nobody's record to rewrite, and the integration must not find it as its page
        assert snapshot.managed_by_id is None
        assert (snapshot.external_source, snapshot.external_id) == (None, None)
        assert snapshot.owned_by_id == bot.id
        assert ProjectPage.objects.filter(page=snapshot, project=project).exists()
        tasks.copy_transaction.delay.assert_called_once()
        tasks.copy_version.delay.assert_called_once_with(
            page_id=str(snapshot.id), existing_instance=None, user_id=str(bot.id)
        )
        tasks.copy_assets.delay.assert_called_once()
        # the original is untouched
        managed.refresh_from_db()
        assert (managed.managed_by_id, managed.external_id, managed.frozen_at) == (bot.id, "privileged-access", None)

    def test_takes_a_name(self, api_key_client, managed, workspace, project, tasks):
        response = self.snapshot(api_key_client, workspace, project, managed, name="Audit 2026-12")

        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["name"] == "Audit 2026-12"

    def test_nobody_changes_a_snapshot(self, api_key_client, bot_client, managed, workspace, project, tasks):
        snapshot = Page.objects.get(pk=self.snapshot(bot_client, workspace, project, managed).data["id"])

        for client in (bot_client, api_key_client):
            for change in ({"description_html": "<p>x</p>"}, {"managed": True}, {"is_locked": False}):
                response = client.patch(page_url(workspace, project, snapshot), change, format="json")
                assert response.status_code == status.HTTP_400_BAD_REQUEST
                assert response.data["error_code"] == ERROR_CODES["PAGE_FROZEN"]
            response = client.post(
                f"{page_url(workspace, project, snapshot)}versions/", {"description_html": "<p>x</p>"}, format="json"
            )
            assert response.status_code == status.HTTP_400_BAD_REQUEST

        snapshot.refresh_from_db()
        assert snapshot.description_html == "<p>v1</p>"
        assert snapshot.is_locked is True
        assert PageVersion.objects.filter(page=snapshot).count() == 0

    def test_a_private_page_of_someone_else_cannot_be_copied(self, bot_client, workspace, project, create_user, tasks):
        page = Page.objects.create(name="Private", workspace=workspace, owned_by=create_user, access=1)
        ProjectPage.objects.create(workspace=workspace, project=project, page=page)

        response = self.snapshot(bot_client, workspace, project, page)

        assert response.status_code in (status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND)
        assert not Page.objects.filter(frozen_at__isnull=False).exists()
