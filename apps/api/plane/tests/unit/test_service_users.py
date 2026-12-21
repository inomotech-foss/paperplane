# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import json
import uuid

import pytest
from django.core.management import CommandError, call_command

from plane.db.models import (
    APIToken,
    Project,
    ProjectMember,
    User,
    Workspace,
    WorkspaceMember,
)
from plane.license.utils.service_users import (
    ServiceUserError,
    parse_service_user_clients,
    parse_service_users,
    provision_service_users,
)

TOKEN = "plane_api_" + "a" * 32
ROTATED = "plane_api_" + "b" * 32
CLIENT = "0b5c1f4e-1f2a-4c7e-9d3b-6a8e2f1c0d9a"


@pytest.fixture
def workspace(db):
    owner = User.objects.create(email="owner@example.com", username=uuid.uuid4().hex)
    workspace = Workspace.objects.create(name="Inomo", slug="inomo", owner=owner)
    return workspace


@pytest.fixture
def project(workspace):
    return Project.objects.create(name="Invoices", identifier="ISFUN", workspace=workspace)


@pytest.fixture
def token_file(tmp_path):
    def write(value=TOKEN, name="token"):
        path = tmp_path / name
        path.write_text(value + "\n")
        return str(path)

    return write


@pytest.fixture
def provision(token_file):
    def run(token=TOKEN, **entry):
        spec = {"name": "marmot", "projects": ["isfun"], "tokenFile": token_file(token), **entry}
        return provision_service_users(
            {"PROVISION_SERVICE_USERS": json.dumps([spec]), "PROVISION_WORKSPACE_SLUG": "inomo"}
        )

    return run


@pytest.mark.unit
@pytest.mark.django_db
class TestProvisioning:
    def test_creates_a_bot_that_cannot_sign_in(self, provision, project):
        provision()

        user = User.objects.get(username="marmot")
        assert user.is_bot is True
        assert user.is_active is True
        assert user.email == "marmot@service.internal"
        assert user.has_usable_password() is False

    def test_joins_the_workspace_and_the_projects(self, provision, project):
        provision()

        user = User.objects.get(username="marmot")
        assert WorkspaceMember.objects.get(member=user, workspace=project.workspace).role == 15
        assert ProjectMember.objects.get(member=user, project=project).role == 15

    def test_the_mounted_token_authenticates_the_bot(self, provision, project):
        provision()

        token = APIToken.objects.get(token=TOKEN)
        assert token.user.username == "marmot"
        assert token.is_active is True
        assert token.workspace == project.workspace

    def test_a_second_run_changes_nothing(self, provision, project):
        provision()
        stamp = APIToken.objects.get(token=TOKEN).updated_at

        result = provision()

        assert result == {"marmot": []}
        assert User.objects.filter(username="marmot").count() == 1
        assert APIToken.objects.get(token=TOKEN).updated_at == stamp

    def test_a_rotated_token_replaces_the_old_one(self, provision, project):
        provision()

        result = provision(token=ROTATED)

        assert result == {"marmot": ["token"]}
        assert not APIToken.objects.filter(token=TOKEN).exists()
        assert APIToken.objects.get(token=ROTATED).user.username == "marmot"

    def test_tokens_the_bot_made_itself_are_left_alone(self, provision, project):
        provision()
        user = User.objects.get(username="marmot")
        APIToken.objects.create(user=user, label="by hand", token="plane_api_" + "c" * 32)

        provision(token=ROTATED)

        assert APIToken.objects.filter(user=user).count() == 2

    def test_a_removed_membership_comes_back(self, provision, project):
        provision()
        user = User.objects.get(username="marmot")
        ProjectMember.objects.filter(member=user).update(is_active=False)

        provision()

        assert ProjectMember.objects.get(member=user, project=project).is_active is True

    def test_a_deactivated_bot_is_reactivated(self, provision, project):
        provision()
        User.objects.filter(username="marmot").update(is_active=False)

        provision()

        assert User.objects.get(username="marmot").is_active is True

    def test_a_missing_project_does_not_stop_the_rest(self, provision, project):
        provision(projects=["ISFUN", "LATER"])

        user = User.objects.get(username="marmot")
        assert ProjectMember.objects.filter(member=user).count() == 1

    def test_a_persons_account_is_never_taken_over(self, provision, project):
        User.objects.create(email="nils@example.com", username="nils")

        with pytest.raises(ServiceUserError, match="belongs to a person"):
            provision(email="nils@example.com")

    def test_a_token_held_by_someone_else_is_refused(self, provision, project):
        other = User.objects.create(email="other@example.com", username="other")
        APIToken.objects.create(user=other, token=TOKEN)

        with pytest.raises(ServiceUserError, match="another user"):
            provision()

    def test_a_client_id_user_gets_no_token(self, project):
        spec = {"name": "marmot", "projects": ["isfun"], "clientId": CLIENT}

        provision_service_users({"PROVISION_SERVICE_USERS": json.dumps([spec]), "PROVISION_WORKSPACE_SLUG": "inomo"})

        user = User.objects.get(username="marmot")
        assert ProjectMember.objects.filter(member=user, project=project).exists()
        assert not APIToken.objects.filter(user=user).exists()

    def test_switching_to_a_client_id_retires_the_token(self, provision, project):
        provision()
        spec = {"name": "marmot", "projects": ["isfun"], "clientId": CLIENT}

        result = provision_service_users(
            {"PROVISION_SERVICE_USERS": json.dumps([spec]), "PROVISION_WORKSPACE_SLUG": "inomo"}
        )

        assert result == {"marmot": ["token retired"]}
        assert APIToken.objects.get(token=TOKEN).is_active is False

    def test_a_missing_workspace_is_refused(self, provision, project):
        with pytest.raises(ServiceUserError, match="does not exist"):
            provision(workspace="elsewhere")


@pytest.mark.unit
class TestParsing:
    def test_nothing_is_declared(self):
        assert parse_service_users("") == []

    def test_a_client_id_or_a_token_file_is_required(self):
        with pytest.raises(ServiceUserError, match="set clientId or tokenFile"):
            parse_service_users(json.dumps([{"name": "marmot"}]), "inomo")

    def test_a_client_id_needs_no_token(self):
        users = parse_service_users(json.dumps([{"name": "marmot", "clientId": CLIENT}]), "inomo")

        assert users[0]["client_id"] == CLIENT
        assert users[0]["token"] is None

    def test_a_shared_client_id_is_refused(self):
        raw = json.dumps([{"name": "one", "clientId": CLIENT}, {"name": "two", "clientId": CLIENT.upper()}])

        with pytest.raises(ServiceUserError, match="share a clientId"):
            parse_service_users(raw, "inomo")
        with pytest.raises(ServiceUserError, match="used twice"):
            parse_service_user_clients(raw)

    def test_clients_map_to_emails_without_reading_token_files(self):
        raw = json.dumps(
            [
                {"name": "marmot", "clientId": CLIENT.upper()},
                {"name": "legacy", "tokenFile": "/nonexistent/token"},
            ]
        )

        assert parse_service_user_clients(raw) == {CLIENT: "marmot@service.internal"}

    def test_client_ids_are_validated(self):
        with pytest.raises(ServiceUserError, match="not a valid client id"):
            parse_service_users(json.dumps([{"name": "marmot", "clientId": "has space"}]), "inomo")

    def test_a_short_token_is_refused(self, token_file):
        raw = json.dumps([{"name": "marmot", "tokenFile": token_file("short")}])

        with pytest.raises(ServiceUserError, match="at least"):
            parse_service_users(raw, "inomo")

    def test_an_unreadable_token_file_is_refused(self):
        raw = json.dumps([{"name": "marmot", "tokenFile": "/nonexistent/token"}])

        with pytest.raises(ServiceUserError, match="cannot read"):
            parse_service_users(raw, "inomo")

    def test_a_workspace_is_required(self, token_file):
        raw = json.dumps([{"name": "marmot", "tokenFile": token_file()}])

        with pytest.raises(ServiceUserError, match="workspace"):
            parse_service_users(raw, "")

    def test_names_are_validated(self, token_file):
        raw = json.dumps([{"name": "Not ok!", "tokenFile": token_file()}])

        with pytest.raises(ServiceUserError, match="lowercase"):
            parse_service_users(raw, "inomo")

    def test_roles_are_validated(self, token_file):
        raw = json.dumps([{"name": "marmot", "tokenFile": token_file(), "projectRole": 30}])

        with pytest.raises(ServiceUserError, match="projectRole"):
            parse_service_users(raw, "inomo")

    def test_a_shared_token_is_refused(self, token_file):
        path = token_file()
        raw = json.dumps([{"name": "one", "tokenFile": path}, {"name": "two", "tokenFile": path}])

        with pytest.raises(ServiceUserError, match="share a token"):
            parse_service_users(raw, "inomo")


@pytest.mark.unit
@pytest.mark.django_db
class TestCommand:
    def test_nothing_happens_when_none_are_declared(self, monkeypatch):
        monkeypatch.delenv("PROVISION_SERVICE_USERS", raising=False)

        call_command("provision_service_users")

        assert not User.objects.filter(is_bot=True).exists()

    def test_a_misconfiguration_fails_the_start(self, monkeypatch):
        monkeypatch.setenv("PROVISION_SERVICE_USERS", "not json")

        with pytest.raises(CommandError, match="not valid JSON"):
            call_command("provision_service_users")
