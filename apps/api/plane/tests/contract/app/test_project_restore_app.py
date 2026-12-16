# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Restoring (unarchiving) an archived project through the app endpoint.

A project ADMIN or MEMBER can restore the project. A workspace ADMIN can
restore it without being a member of it, and can then join it, also when it
is secret (network=0), through the self-join endpoint. Workspace members and
guests who are not project admins or members cannot restore it. Archiving
still needs a project membership.
"""

from uuid import uuid4

import pytest
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from plane.db.models import Project, ProjectMember, User, WorkspaceMember

ADMIN = 20
MEMBER = 15
GUEST = 5

pytestmark = [pytest.mark.contract, pytest.mark.django_db]


def _archive_url(slug, project_id):
    return f"/api/workspaces/{slug}/projects/{project_id}/archive/"


def _join_url(slug):
    return f"/api/users/me/workspaces/{slug}/projects/invitations/"


def _client_for(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _workspace_user(workspace, role, prefix):
    unique = uuid4().hex[:8]
    user = User.objects.create(email=f"{prefix}-{unique}@plane.so", username=f"{prefix}_{unique}")
    WorkspaceMember.objects.create(workspace=workspace, member=user, role=role, is_active=True)
    return user


@pytest.fixture
def archived_project(workspace):
    """A secret project, archived, whose only admin is someone else."""
    importer = _workspace_user(workspace, ADMIN, "importer")
    project = Project.objects.create(
        name="Imported",
        identifier="IMP",
        workspace=workspace,
        network=0,
        archived_at=timezone.now(),
    )
    ProjectMember.objects.create(project=project, workspace=workspace, member=importer, role=ADMIN, is_active=True)
    return project


class TestProjectRestoreApp:
    def test_workspace_admin_who_is_not_a_member_can_restore_and_join(self, workspace, archived_project):
        admin = _workspace_user(workspace, ADMIN, "wsadmin")
        client = _client_for(admin)

        response = client.delete(_archive_url(workspace.slug, archived_project.id))

        assert response.status_code == status.HTTP_204_NO_CONTENT, response.data
        archived_project.refresh_from_db()
        assert archived_project.archived_at is None
        assert not ProjectMember.objects.filter(project=archived_project, member=admin).exists()

        response = client.post(_join_url(workspace.slug), {"project_ids": [str(archived_project.id)]}, format="json")

        assert response.status_code == status.HTTP_201_CREATED, response.data
        assert ProjectMember.objects.get(project=archived_project, member=admin, is_active=True).role == ADMIN

    @pytest.mark.parametrize("workspace_role", [MEMBER, GUEST])
    def test_workspace_member_or_guest_who_is_not_a_member_cannot_restore(
        self, workspace, archived_project, workspace_role
    ):
        user = _workspace_user(workspace, workspace_role, "wsuser")

        response = _client_for(user).delete(_archive_url(workspace.slug, archived_project.id))

        assert response.status_code == status.HTTP_403_FORBIDDEN
        archived_project.refresh_from_db()
        assert archived_project.archived_at is not None

    @pytest.mark.parametrize("project_role", [ADMIN, MEMBER])
    def test_project_admin_or_member_can_restore(self, workspace, archived_project, project_role):
        user = _workspace_user(workspace, MEMBER if project_role == MEMBER else ADMIN, "projuser")
        ProjectMember.objects.create(
            project=archived_project, workspace=workspace, member=user, role=project_role, is_active=True
        )

        response = _client_for(user).delete(_archive_url(workspace.slug, archived_project.id))

        assert response.status_code == status.HTTP_204_NO_CONTENT
        archived_project.refresh_from_db()
        assert archived_project.archived_at is None

    def test_project_guest_cannot_restore(self, workspace, archived_project):
        user = _workspace_user(workspace, GUEST, "projguest")
        ProjectMember.objects.create(
            project=archived_project, workspace=workspace, member=user, role=GUEST, is_active=True
        )

        response = _client_for(user).delete(_archive_url(workspace.slug, archived_project.id))

        assert response.status_code == status.HTTP_403_FORBIDDEN
        archived_project.refresh_from_db()
        assert archived_project.archived_at is not None

    def test_inactive_project_member_cannot_restore(self, workspace, archived_project):
        user = _workspace_user(workspace, MEMBER, "removed")
        ProjectMember.objects.create(
            project=archived_project, workspace=workspace, member=user, role=MEMBER, is_active=False
        )

        response = _client_for(user).delete(_archive_url(workspace.slug, archived_project.id))

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_workspace_admin_who_is_not_a_member_still_cannot_archive(self, workspace):
        project = Project.objects.create(name="Active", identifier="ACT", workspace=workspace, network=2)
        admin = _workspace_user(workspace, ADMIN, "wsadmin")

        response = _client_for(admin).post(_archive_url(workspace.slug, project.id))

        assert response.status_code == status.HTTP_403_FORBIDDEN
        project.refresh_from_db()
        assert project.archived_at is None
