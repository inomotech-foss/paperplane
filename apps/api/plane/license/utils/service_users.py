# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Service users declared by the deployment.

A service user is a bot account another system uses through the API, such as
an integration that locks work items. The chart lists them in
PROVISION_SERVICE_USERS, so the account and its memberships are reproduced on
every deploy instead of being set up by hand. Nobody signs in as one: it has no
usable password. Its caller reaches it in one of two ways:

- clientId: the caller sends an access token from the identity provider, and
  the token's client id picks the user (see ServiceUserTokenAuthentication).
  Nothing secret is stored.
- tokenFile: the chart mounts an API token as a file, and it is stored as the
  user's API token.
"""

# Python imports
import json
import logging
import os
import re

# Django imports
from django.db import IntegrityError, transaction

# Module imports
from plane.db.models import (
    APIToken,
    Profile,
    Project,
    ProjectMember,
    ProjectUserProperty,
    User,
    Workspace,
    WorkspaceMember,
)
from plane.utils.live_access import notify_live_access_changed

logger = logging.getLogger("plane.license")

ENV_KEY = "PROVISION_SERVICE_USERS"
ROLES = {20, 15, 5}
MIN_TOKEN_LENGTH = 32
NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{1,38}$")
CLIENT_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._:/-]{0,254}$")
# The token row the deploy owns. Tokens the user creates by other means are left
# alone, and this one is never mistaken for them.
TOKEN_LABEL = "provisioned"
BOT_USER_TYPE = 1


class ServiceUserError(Exception):
    """A declared service user is misconfigured."""


def _role(value, what):
    try:
        role = int(value)
    except (TypeError, ValueError):
        raise ServiceUserError(f"{what} must be 20, 15 or 5")
    if role not in ROLES:
        raise ServiceUserError(f"{what} must be 20, 15 or 5")
    return role


def _read_token(name, path):
    if not path:
        raise ServiceUserError(f"Service user {name}: tokenFile is required")
    try:
        with open(path, encoding="utf-8") as handle:
            token = handle.read().strip()
    except OSError as exc:
        raise ServiceUserError(f"Service user {name}: cannot read its token from {path}: {exc}") from exc
    if len(token) < MIN_TOKEN_LENGTH:
        raise ServiceUserError(f"Service user {name}: the token must be at least {MIN_TOKEN_LENGTH} characters")
    return token


def _client_id(name, value):
    client_id = str(value or "").strip().lower()
    if client_id and not CLIENT_ID_PATTERN.match(client_id):
        raise ServiceUserError(f"Service user {name}: clientId {client_id!r} is not a valid client id")
    return client_id


def _entries(raw):
    if not (raw or "").strip():
        return []
    try:
        entries = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ServiceUserError(f"{ENV_KEY} is not valid JSON: {exc}") from exc
    if not isinstance(entries, list):
        raise ServiceUserError(f"{ENV_KEY} must be a list")
    for entry in entries:
        if not isinstance(entry, dict):
            raise ServiceUserError(f"{ENV_KEY} entries must be objects")
    return entries


def _identity(entry):
    name = str(entry.get("name") or "").strip().lower()
    if not NAME_PATTERN.match(name):
        raise ServiceUserError(
            f"Service user name {name!r} must be 2-39 lowercase letters, digits, '-' or '_', "
            "starting with a letter or digit"
        )
    email = str(entry.get("email") or f"{name}@service.internal").strip().lower()
    return name, email, _client_id(name, entry.get("clientId"))


def parse_service_user_clients(raw):
    """Map each clientId to its user's email. Reads no token files."""
    clients = {}
    for entry in _entries(raw):
        name, email, client_id = _identity(entry)
        if not client_id:
            continue
        if client_id in clients:
            raise ServiceUserError(f"Service user {name}: clientId {client_id} is used twice")
        clients[client_id] = email
    return clients


def parse_service_users(raw, default_workspace=""):
    """Validate the chart's list. Raises before anything is written."""
    users, seen = [], set()
    for entry in _entries(raw):
        name, email, client_id = _identity(entry)
        if name in seen:
            raise ServiceUserError(f"Service user {name} is listed twice")
        seen.add(name)

        workspace = str(entry.get("workspace") or default_workspace or "").strip().lower()
        if not workspace:
            raise ServiceUserError(f"Service user {name}: set workspace or provision.workspace.slug")
        projects = entry.get("projects") or []
        if not isinstance(projects, list):
            raise ServiceUserError(f"Service user {name}: projects must be a list of identifiers")
        token_file = entry.get("tokenFile")
        if not (client_id or token_file):
            raise ServiceUserError(f"Service user {name}: set clientId or tokenFile")

        users.append(
            {
                "name": name,
                "display_name": str(entry.get("displayName") or name).strip()[:255],
                "email": email,
                "client_id": client_id,
                "workspace": workspace,
                "workspace_role": _role(entry.get("workspaceRole", 15), f"Service user {name}: workspaceRole"),
                "project_role": _role(entry.get("projectRole", 15), f"Service user {name}: projectRole"),
                "projects": [str(p).strip().upper() for p in projects if str(p).strip()],
                "token": _read_token(name, token_file) if token_file else None,
            }
        )

    tokens = [user["token"] for user in users if user["token"]]
    if len(set(tokens)) != len(tokens):
        raise ServiceUserError("Two service users share a token")
    clients = [user["client_id"] for user in users if user["client_id"]]
    if len(set(clients)) != len(clients):
        raise ServiceUserError("Two service users share a clientId")
    return users


def _ensure_user(spec):
    user = User.objects.filter(email=spec["email"]).first()
    if user is None:
        if User.objects.filter(username=spec["name"]).exists():
            raise ServiceUserError(f"Service user {spec['name']}: the username is taken by another account")
        user = User(email=spec["email"], username=spec["name"])
        # Only its token reaches it, never a password.
        user.set_unusable_password()
        user.is_bot = True
        user.is_active = True
        user.is_password_autoset = True
        user.display_name = spec["display_name"]
        user.first_name = spec["display_name"]
        user.save()
        Profile.objects.get_or_create(user=user)
        return user, True

    if not user.is_bot:
        # Promoting a person's account would hand their identity to a token.
        raise ServiceUserError(f"Service user {spec['name']}: {spec['email']} belongs to a person, not a bot")

    changed = []
    for field, value in (("is_active", True), ("display_name", spec["display_name"])):
        if getattr(user, field) != value:
            setattr(user, field, value)
            changed.append(field)
    if changed:
        user.save(update_fields=changed)
    Profile.objects.get_or_create(user=user)
    return user, bool(changed)


def _ensure_workspace_member(user, workspace, role):
    member = WorkspaceMember.objects.filter(workspace=workspace, member=user).first()
    if member is None:
        WorkspaceMember.objects.create(workspace=workspace, member=user, role=role)
        return True
    if member.role != role or not member.is_active:
        member.role, member.is_active = role, True
        member.save(update_fields=["role", "is_active"])
        return True
    return False


def _ensure_project_member(user, project, role):
    member = ProjectMember.objects.filter(project=project, member=user).first()
    changed = False
    if member is None:
        ProjectMember.objects.create(project=project, member=user, role=role)
        changed = True
    elif member.role != role or not member.is_active:
        member.role, member.is_active = role, True
        member.save(update_fields=["role", "is_active"])
        notify_live_access_changed(project=project.id, user=user.id)
        changed = True
    ProjectUserProperty.objects.get_or_create(user=user, project=project)
    return changed


def _retire_token(user):
    """A user switched to clientId: its old provisioned token stops working."""
    return bool(APIToken.objects.filter(user=user, label=TOKEN_LABEL, is_active=True).update(is_active=False))


def _ensure_token(user, workspace, token):
    claimed = APIToken.objects.filter(token=token).exclude(user=user).first()
    if claimed is not None:
        raise ServiceUserError(f"Service user {user.username}: its token already belongs to another user")

    row = APIToken.objects.filter(user=user, label=TOKEN_LABEL).first()
    fields = {
        "token": token,
        "is_active": True,
        "user_type": BOT_USER_TYPE,
        "workspace": workspace,
        "expired_at": None,
        "description": "Managed by the deployment. Rotate it there, not here.",
    }
    if row is None:
        APIToken.objects.create(user=user, label=TOKEN_LABEL, **fields)
        return True

    changed = [field for field, value in fields.items() if getattr(row, field) != value]
    if not changed:
        return False
    for field in changed:
        setattr(row, field, fields[field])
    row.save(update_fields=changed)
    return True


def provision_service_user(spec):
    """Reconcile one validated entry. Returns a list of what changed."""
    workspace = Workspace.objects.filter(slug=spec["workspace"]).first()
    if workspace is None:
        raise ServiceUserError(f"Service user {spec['name']}: workspace {spec['workspace']} does not exist")

    changes = []
    with transaction.atomic():
        user, changed = _ensure_user(spec)
        if changed:
            changes.append("account")
        if _ensure_workspace_member(user, workspace, spec["workspace_role"]):
            changes.append(f"workspace {workspace.slug}")

        projects = {
            project.identifier: project
            for project in Project.objects.filter(workspace=workspace, identifier__in=spec["projects"])
        }
        for identifier in spec["projects"]:
            project = projects.get(identifier)
            if project is None:
                # A project created later is joined on the next deploy, so a
                # missing one must not take the API down.
                logger.warning("Service user %s: project %s not found in %s", spec["name"], identifier, workspace.slug)
                continue
            if _ensure_project_member(user, project, spec["project_role"]):
                changes.append(f"project {identifier}")

        if spec["token"]:
            if _ensure_token(user, workspace, spec["token"]):
                changes.append("token")
        elif _retire_token(user):
            changes.append("token retired")
    return changes


def provision_service_users(environ=None):
    """Reconcile every declared service user. Returns {name: changes}."""
    environ = os.environ if environ is None else environ
    users = parse_service_users(environ.get(ENV_KEY, ""), environ.get("PROVISION_WORKSPACE_SLUG", ""))
    results = {}
    for spec in users:
        try:
            results[spec["name"]] = provision_service_user(spec)
        except IntegrityError:
            # Replicas start together during a rollout. The one that lost the
            # race finds the rows the other created.
            results[spec["name"]] = provision_service_user(spec)
    return results
