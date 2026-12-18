# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Work item locks: a service user holds an invoice and its lines; tasks under it stay open."""

from decimal import Decimal
from uuid import uuid4

import pytest
from rest_framework import status
from rest_framework.test import APIClient

from plane.db.models import (
    APIToken,
    Issue,
    IssueActivity,
    IssueComment,
    IssueLock,
    IssueProperty,
    IssuePropertyValue,
    IssueType,
    Project,
    ProjectIssueType,
    ProjectMember,
    State,
    User,
    WorkspaceMember,
)
from plane.utils.derived_properties import refresh_derived_values

ADMIN, MEMBER = 20, 15


def make_user(workspace, name, role, project=None, is_bot=False):
    user = User.objects.create(
        email=f"{name}-{uuid4().hex[:6]}@example.com",
        username=f"{name}_{uuid4().hex[:6]}",
        first_name=name.title(),
        display_name=name,
        is_bot=is_bot,
    )
    WorkspaceMember.objects.create(workspace=workspace, member=user, role=role)
    if project is not None:
        ProjectMember.objects.create(project=project, member=user, role=role)
    return user


def client_for(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.fixture
def project(workspace, create_user):
    project = Project.objects.create(
        workspace=workspace, name="Sales Funnel", identifier="ISFUN", is_issue_type_enabled=True
    )
    State.objects.create(workspace=workspace, project=project, name="Backlog", color="#000000", default=True)
    ProjectMember.objects.create(project=project, member=create_user, role=ADMIN)
    return project


@pytest.fixture
def setup(workspace, project, create_user):
    types = {}
    for name in ("Invoice", "Invoice line", "Task"):
        issue_type = IssueType.objects.create(workspace=workspace, name=name)
        ProjectIssueType.objects.create(project=project, issue_type=issue_type, workspace=workspace)
        types[name] = issue_type
    invoice = Issue.objects.create(workspace=workspace, project=project, name="Invoice 7", type=types["Invoice"])
    line = Issue.objects.create(
        workspace=workspace, project=project, name="Hardware", type=types["Invoice line"], parent=invoice
    )
    task = Issue.objects.create(
        workspace=workspace, project=project, name="Call purchasing", type=types["Task"], parent=invoice
    )
    quantity = IssueProperty.objects.create(
        workspace=workspace, project=project, name="Quantity", display_name="Quantity", property_type="DECIMAL"
    )
    net = IssueProperty.objects.create(
        workspace=workspace,
        project=project,
        name="Net",
        display_name="Net",
        property_type="DECIMAL",
        derivation="ROLLUP",
        derivation_config={"source": str(quantity.id), "function": "sum", "scope": "children"},
    )
    marmot = make_user(workspace, "marmot", MEMBER, project, is_bot=True)
    member = make_user(workspace, "member", MEMBER, project)
    return {
        "types": types,
        "invoice": invoice,
        "line": line,
        "task": task,
        "quantity": quantity,
        "net": net,
        "marmot": marmot,
        "member": member,
        "admin": create_user,
    }


def base(workspace, project):
    return f"/api/workspaces/{workspace.slug}/projects/{project.id}"


def lock_invoice(workspace, project, setup, **extra):
    data = {
        "reason": "Handed to Marmot",
        "unlock_roles": ["admin"],
        "child_types": [str(setup["types"]["Invoice line"].id)],
        **extra,
    }
    return client_for(setup["marmot"]).post(
        f"{base(workspace, project)}/issues/{setup['invoice'].id}/lock/", data, format="json"
    )


@pytest.mark.contract
@pytest.mark.django_db
class TestLocking:
    def test_the_holder_locks_and_everyone_sees_it(self, workspace, project, setup):
        response = lock_invoice(workspace, project, setup)

        assert response.status_code == status.HTTP_201_CREATED, response.data
        assert response.data["reason"] == "Handed to Marmot"
        assert response.data["can_edit"] is True
        seen = client_for(setup["member"]).get(f"{base(workspace, project)}/issues/{setup['line'].id}/lock/")
        assert seen.status_code == status.HTTP_200_OK
        assert seen.data["issue_id"] == str(setup["invoice"].id)
        assert seen.data["can_edit"] is False
        assert seen.data["can_unlock"] is False
        assert IssueActivity.objects.filter(issue=setup["invoice"], field="lock", verb="locked").exists()

    def test_a_task_below_is_not_covered(self, workspace, project, setup):
        lock_invoice(workspace, project, setup)

        response = client_for(setup["member"]).get(f"{base(workspace, project)}/issues/{setup['task'].id}/lock/")

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_someone_else_cannot_take_it(self, workspace, project, setup):
        lock_invoice(workspace, project, setup)

        response = client_for(setup["member"]).post(
            f"{base(workspace, project)}/issues/{setup['invoice'].id}/lock/", {}, format="json"
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert IssueLock.objects.get(issue=setup["invoice"]).locked_by == setup["marmot"]

    @pytest.mark.parametrize(
        "data, message",
        [
            ({"unlock_roles": ["owner"]}, "unlock_roles"),
            ({"child_types": ["not-an-id"]}, "child_types"),
            ({"child_types": [str(uuid4())]}, "work item type of this project"),
            ({"unlock_users": [str(uuid4())]}, "member of the workspace"),
        ],
    )
    def test_rejects_bad_settings(self, workspace, project, setup, data, message):
        response = lock_invoice(workspace, project, setup, **data)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert message in str(response.data)


@pytest.mark.contract
@pytest.mark.django_db
class TestEnforcement:
    @pytest.fixture(autouse=True)
    def locked(self, workspace, project, setup):
        assert lock_invoice(workspace, project, setup).status_code == status.HTTP_201_CREATED

    def test_others_cannot_edit_the_invoice(self, workspace, project, setup):
        response = client_for(setup["admin"]).patch(
            f"{base(workspace, project)}/issues/{setup['invoice'].id}/", {"name": "Changed"}, format="json"
        )

        assert response.status_code == status.HTTP_423_LOCKED
        assert "locked by marmot: Handed to Marmot" in response.data["error"]
        setup["invoice"].refresh_from_db()
        assert setup["invoice"].name == "Invoice 7"

    def test_others_cannot_change_a_line_or_its_fields(self, workspace, project, setup):
        client = client_for(setup["member"])
        renamed = client.patch(
            f"{base(workspace, project)}/issues/{setup['line'].id}/", {"name": "Changed"}, format="json"
        )
        valued = client.put(
            f"{base(workspace, project)}/issues/{setup['line'].id}/property-values/",
            {str(setup["quantity"].id): 5},
            format="json",
        )

        assert renamed.status_code == status.HTTP_423_LOCKED
        assert valued.status_code == status.HTTP_423_LOCKED
        assert not IssuePropertyValue.objects.filter(issue=setup["line"], is_derived=False).exists()

    def test_others_cannot_add_or_delete_lines(self, workspace, project, setup):
        client = client_for(setup["member"])
        created = client.post(
            f"{base(workspace, project)}/issues/",
            {
                "name": "Extra line",
                "parent_id": str(setup["invoice"].id),
                "type_id": str(setup["types"]["Invoice line"].id),
            },
            format="json",
        )
        deleted = client.delete(f"{base(workspace, project)}/issues/{setup['line'].id}/")

        assert created.status_code == status.HTTP_423_LOCKED
        assert deleted.status_code == status.HTTP_423_LOCKED
        assert Issue.objects.filter(parent=setup["invoice"]).count() == 2

    def test_others_cannot_move_a_line_in_by_bulk(self, workspace, project, setup):
        loose = Issue.objects.create(
            workspace=workspace, project=project, name="Loose line", type=setup["types"]["Invoice line"]
        )

        response = client_for(setup["member"]).post(
            f"{base(workspace, project)}/issues/{setup['invoice'].id}/sub-issues/",
            {"sub_issue_ids": [str(loose.id)]},
            format="json",
        )

        assert response.status_code == status.HTTP_423_LOCKED
        loose.refresh_from_db()
        assert loose.parent_id is None

    def test_tasks_below_and_comments_stay_open(self, workspace, project, setup):
        client = client_for(setup["member"])
        task = client.patch(
            f"{base(workspace, project)}/issues/{setup['task'].id}/", {"name": "Call purchasing again"}, format="json"
        )
        new_task = client.post(
            f"{base(workspace, project)}/issues/",
            {"name": "Chase PO", "parent_id": str(setup["invoice"].id), "type_id": str(setup["types"]["Task"].id)},
            format="json",
        )
        comment = client.post(
            f"{base(workspace, project)}/issues/{setup['invoice'].id}/comments/",
            {"comment_html": "<p>Customer asked for a copy</p>"},
            format="json",
        )

        assert task.status_code == status.HTTP_204_NO_CONTENT, task.data
        assert new_task.status_code == status.HTTP_201_CREATED, new_task.data
        assert comment.status_code == status.HTTP_201_CREATED, comment.data
        assert IssueComment.objects.filter(issue=setup["invoice"]).exists()

    def test_the_holder_keeps_working(self, workspace, project, setup, django_capture_on_commit_callbacks):
        client = client_for(setup["marmot"])
        with django_capture_on_commit_callbacks(execute=True):
            renamed = client.patch(
                f"{base(workspace, project)}/issues/{setup['invoice'].id}/", {"name": "Invoice 7 (sent)"}, format="json"
            )
            valued = client.put(
                f"{base(workspace, project)}/issues/{setup['line'].id}/property-values/",
                {str(setup["quantity"].id): 5},
                format="json",
            )

        assert renamed.status_code == status.HTTP_204_NO_CONTENT, renamed.data
        assert valued.status_code == status.HTTP_200_OK, valued.data
        # the roll-up onto the locked invoice is computed, not refused
        refresh_derived_values(project.id)
        net = IssuePropertyValue.objects.get(issue=setup["invoice"], property=setup["net"])
        assert net.is_derived and net.value_number == Decimal("5")


@pytest.mark.contract
@pytest.mark.django_db
class TestUnlocking:
    @pytest.fixture(autouse=True)
    def locked(self, workspace, project, setup):
        assert lock_invoice(workspace, project, setup).status_code == status.HTTP_201_CREATED

    def url(self, workspace, project, setup):
        return f"{base(workspace, project)}/issues/{setup['invoice'].id}/lock/"

    def test_a_member_cannot_unlock(self, workspace, project, setup):
        response = client_for(setup["member"]).delete(self.url(workspace, project, setup))

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert IssueLock.objects.filter(issue=setup["invoice"]).exists()

    def test_an_admin_can_force_it_and_it_is_recorded(self, workspace, project, setup):
        response = client_for(setup["admin"]).delete(
            self.url(workspace, project, setup), {"reason": "Marmot is down"}, format="json"
        )

        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert not IssueLock.objects.filter(issue=setup["invoice"]).exists()
        activity = IssueActivity.objects.get(issue=setup["invoice"], field="lock", verb="unlocked")
        assert activity.actor == setup["admin"]
        assert activity.comment == "unlocked the work item locked by marmot: Marmot is down"
        edited = client_for(setup["member"]).patch(
            f"{base(workspace, project)}/issues/{setup['line'].id}/", {"name": "Fixed"}, format="json"
        )
        assert edited.status_code == status.HTTP_204_NO_CONTENT

    def test_a_named_user_can_unlock(self, workspace, project, setup):
        client_for(setup["marmot"]).post(
            self.url(workspace, project, setup), {"unlock_users": [str(setup["member"].id)]}, format="json"
        )

        response = client_for(setup["member"]).delete(self.url(workspace, project, setup))

        assert response.status_code == status.HTTP_204_NO_CONTENT

    def test_the_holder_hands_it_back(self, workspace, project, setup):
        response = client_for(setup["marmot"]).delete(self.url(workspace, project, setup))

        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert IssueActivity.objects.get(issue=setup["invoice"], verb="unlocked").comment == "unlocked the work item"


@pytest.mark.contract
@pytest.mark.django_db
class TestPublicApi:
    def test_a_service_user_locks_through_v1_and_others_get_423(self, api_client, workspace, project, setup):
        token = APIToken.objects.create(user=setup["marmot"], label="marmot", token=f"marmot-{uuid4().hex}")
        api_client.credentials(HTTP_X_API_KEY=token.token)
        url = f"/api/v1/workspaces/{workspace.slug}/projects/{project.id}/work-items/{setup['invoice'].id}/lock/"

        locked = api_client.post(
            url,
            {
                "reason": "Handed to Marmot",
                "unlock_roles": ["admin"],
                "child_types": [str(setup["types"]["Invoice line"].id)],
            },
            format="json",
        )
        refused = client_for(setup["member"]).patch(
            f"/api/workspaces/{workspace.slug}/projects/{project.id}/issues/{setup['invoice'].id}/",
            {"name": "Changed"},
            format="json",
        )
        read = api_client.get(url)
        released = api_client.delete(url)

        assert locked.status_code == status.HTTP_201_CREATED, locked.data
        assert refused.status_code == status.HTTP_423_LOCKED
        assert read.status_code == status.HTTP_200_OK and read.data["can_edit"] is True
        assert released.status_code == status.HTTP_204_NO_CONTENT
