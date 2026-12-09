# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from unittest import mock
from uuid import uuid4

import pytest
from rest_framework import status

from plane.api.views.issue import MAX_ATTACHMENT_CONTENT_SIZE
from plane.db.models import APIToken, FileAsset, Issue, Project, ProjectMember, State, User
from plane.utils.issue_type import link_starter_type

S3_STORAGE_PATH = "plane.api.views.issue.S3Storage"


class FakeBody:
    def __init__(self, payload):
        self.payload = payload

    def iter_chunks(self):
        yield self.payload

    closed = False

    def close(self):
        self.closed = True


def make_issue(workspace, project, user, name):
    state = State.objects.filter(project=project, default=True).first() or State.objects.create(
        name="Todo", project=project, workspace=workspace, group="backlog", default=True
    )
    return Issue.objects.create(
        name=name, workspace=workspace, project=project, state=state, created_by=user, type=link_starter_type(project)
    )


@pytest.fixture
def project(db, workspace, create_user):
    project = Project.objects.create(name="P", identifier="P", workspace=workspace, created_by=create_user)
    ProjectMember.objects.create(project=project, member=create_user, role=20, is_active=True)
    return project


@pytest.fixture
def issue(db, workspace, project, create_user):
    return make_issue(workspace, project, create_user, "I")


@pytest.fixture
def attachment(db, workspace, project, issue):
    return FileAsset.objects.create(
        attributes={"name": "notes.md", "type": "text/markdown", "size": 5},
        asset="notes.md",
        size=5,
        workspace=workspace,
        project=project,
        issue=issue,
        entity_type=FileAsset.EntityTypeContext.ISSUE_ATTACHMENT,
        is_uploaded=True,
    )


def content_url(workspace, issue, attachment):
    return (
        f"/api/v1/workspaces/{workspace.slug}/projects/{issue.project_id}/work-items/{issue.id}"
        f"/attachments/{attachment.id}/content/"
    )


@pytest.mark.contract
class TestWorkItemAttachmentContent:
    @pytest.mark.django_db
    def test_returns_bytes_with_stored_type(self, api_key_client, workspace, issue, attachment):
        with mock.patch(S3_STORAGE_PATH) as storage:
            storage.return_value.get_object.return_value = {"Body": FakeBody(b"hello")}
            response = api_key_client.get(content_url(workspace, issue, attachment))

        assert response.status_code == status.HTTP_200_OK
        assert b"".join(response.streaming_content) == b"hello"
        assert storage.return_value.get_object.return_value["Body"].closed
        assert response["Content-Type"] == "text/markdown"
        assert response["Content-Disposition"] == "attachment"
        assert response["X-Content-Type-Options"] == "nosniff"
        storage.return_value.get_object.assert_called_once_with("notes.md")
        storage.return_value.generate_presigned_url.assert_not_called()

    @pytest.mark.django_db
    def test_sets_content_length_from_storage(self, api_key_client, workspace, issue, attachment):
        with mock.patch(S3_STORAGE_PATH) as storage:
            storage.return_value.get_object.return_value = {"Body": FakeBody(b"hello"), "ContentLength": 5}
            response = api_key_client.get(content_url(workspace, issue, attachment))

        assert response["Content-Length"] == "5"

    @pytest.mark.django_db
    def test_stored_size_over_the_limit_is_413(self, api_key_client, workspace, issue, attachment):
        with mock.patch(S3_STORAGE_PATH) as storage:
            storage.return_value.get_object.return_value = {
                "Body": FakeBody(b""),
                "ContentLength": MAX_ATTACHMENT_CONTENT_SIZE + 1,
            }
            response = api_key_client.get(content_url(workspace, issue, attachment))

        assert response.status_code == status.HTTP_413_REQUEST_ENTITY_TOO_LARGE

    @pytest.mark.django_db
    @pytest.mark.parametrize(
        ("stored", "served"),
        [
            ("text/plain\r\nX-Injected: 1", "application/octet-stream"),
            ("text/plain\n", "text/plain"),
            ("t\u00e9xt/plain", "application/octet-stream"),
            ("text/plain; charset=utf-8", "text/plain"),
            ("text/plain/x", "application/octet-stream"),
            ("/plain", "application/octet-stream"),
        ],
    )
    def test_content_type_is_reduced_to_a_plain_media_type(
        self, api_key_client, workspace, issue, attachment, stored, served
    ):
        attachment.attributes["type"] = stored
        attachment.save()
        with mock.patch(S3_STORAGE_PATH) as storage:
            storage.return_value.get_object.return_value = {"Body": FakeBody(b"hello")}
            response = api_key_client.get(content_url(workspace, issue, attachment))

        assert response.status_code == status.HTTP_200_OK
        assert response["Content-Type"] == served

    @pytest.mark.django_db
    def test_too_large_is_413(self, api_key_client, workspace, issue, attachment):
        FileAsset.objects.filter(id=attachment.id).update(size=MAX_ATTACHMENT_CONTENT_SIZE + 1)
        with mock.patch(S3_STORAGE_PATH) as storage:
            response = api_key_client.get(content_url(workspace, issue, attachment))

        assert response.status_code == status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
        storage.return_value.get_object.assert_not_called()

    @pytest.mark.django_db
    def test_not_uploaded_is_400(self, api_key_client, workspace, issue, attachment):
        FileAsset.objects.filter(id=attachment.id).update(is_uploaded=False)
        response = api_key_client.get(content_url(workspace, issue, attachment))

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data == {"error": "The asset is not uploaded.", "status": False}

    @pytest.mark.django_db
    def test_missing_object_is_404(self, api_key_client, workspace, issue, attachment):
        with mock.patch(S3_STORAGE_PATH) as storage:
            storage.return_value.get_object.return_value = None
            response = api_key_client.get(content_url(workspace, issue, attachment))

        assert response.status_code == status.HTTP_404_NOT_FOUND

    @pytest.mark.django_db
    def test_cross_parent_is_404(self, api_key_client, workspace, project, create_user, attachment):
        other = make_issue(workspace, project, create_user, "Other")
        response = api_key_client.get(content_url(workspace, other, attachment))

        assert response.status_code == status.HTTP_404_NOT_FOUND

    @pytest.mark.django_db
    def test_non_member_is_403(self, api_client, workspace, issue, attachment):
        unique_id = uuid4().hex[:8]
        stranger = User.objects.create(email=f"stranger-{unique_id}@plane.so", username=f"stranger_{unique_id}")
        api_client.credentials(HTTP_X_API_KEY=APIToken.objects.create(user=stranger, label="Stranger").token)

        response = api_client.get(content_url(workspace, issue, attachment))

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert response.data == {"error": "You are not allowed to download this attachment"}
