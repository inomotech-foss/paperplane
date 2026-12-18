# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Work item locks: one user holds a work item, everyone else can only read and comment.

A lock covers the work item and the work items below it of the types it names (or all of
them), so an invoice and its line items are held together while tasks under the invoice
stay open. Writes are checked where they reach the
database (`pre_save` / `pre_delete` of the work item and the records hanging off it), so
every route (the web app, the public API, the MCP, imports) is covered without each view
knowing about locks. A write without a signed-in user (background jobs, recomputed
derived values) is never blocked.
"""

# Python imports
import uuid

# Third party imports
from crum import get_current_user
from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone
from django.db.models.signals import pre_delete, pre_save
from rest_framework import serializers, status
from rest_framework.exceptions import APIException

# Module imports
from plane.db.models.issue import IssueAttachment
from plane.db.models import (
    FileAsset,
    Issue,
    IssueActivity,
    IssueAssignee,
    IssueLabel,
    IssueLink,
    IssueLock,
    IssueLockRoleChoices,
    IssuePropertyValue,
    ProjectIssueType,
    ProjectMember,
    WorkspaceMember,
)
from plane.db.mixins import WRITE_GUARDS

ADMIN_ROLE = 20
MAX_DEPTH = 50


class WorkItemLocked(APIException):
    status_code = status.HTTP_423_LOCKED
    default_code = "locked"

    def __init__(self, lock):
        holder = lock.locked_by.display_name or lock.locked_by.email
        reason = f": {lock.reason}" if lock.reason else ""
        super().__init__(
            {
                "error": f"'{lock.issue.name}' is locked by {holder}{reason}",
                "lock": {
                    "issue_id": str(lock.issue_id),
                    "locked_by": str(lock.locked_by_id),
                    "reason": lock.reason,
                },
            }
        )


def _acting_user():
    user = get_current_user()
    if user is None or not getattr(user, "is_authenticated", False):
        return None
    return user


def covers_type(lock, type_id):
    """Whether a lock on an ancestor covers a work item of this type below it."""
    if lock.child_types is None:
        return True
    return type_id is not None and str(type_id) in [str(child_type) for child_type in lock.child_types]


def lock_covering(issue_id, child_type_id=None, as_parent=False):
    """The lock that holds a work item, or None.

    That is a lock on the work item itself, or on an ancestor whose `child_types` include
    the work item's type. With `as_parent`, `issue_id` is the parent of a work item of type
    `child_type_id` about to be created or moved there, so its own lock counts as an
    ancestor's.
    """
    if not as_parent:
        child_type_id = Issue.all_objects.filter(pk=issue_id).values_list("type_id", flat=True).first()
    seen = set()
    current = issue_id
    is_self = not as_parent
    while current and current not in seen and len(seen) < MAX_DEPTH:
        seen.add(current)
        lock = IssueLock.objects.filter(issue_id=current).select_related("locked_by", "issue").first()
        if lock is not None and (is_self or covers_type(lock, child_type_id)):
            return lock
        is_self = False
        current = Issue.all_objects.filter(pk=current).values_list("parent_id", flat=True).first()
    return None


def _raise_if_held(lock, user):
    if lock is not None and lock.locked_by_id != user.id:
        raise WorkItemLocked(lock)


def check_unlocked(issue_id, user=None):
    """Raise WorkItemLocked when `issue_id` is held by a lock that is not the user's."""
    if not issue_id:
        return
    user = user or _acting_user()
    if user is None or not IssueLock.objects.exists():
        return
    _raise_if_held(lock_covering(issue_id), user)


def check_can_place(parent_id, type_id, user=None):
    """Raise WorkItemLocked when a work item of `type_id` may not be put under `parent_id`."""
    if not parent_id:
        return
    user = user or _acting_user()
    if user is None or not IssueLock.objects.exists():
        return
    _raise_if_held(lock_covering(parent_id, type_id, as_parent=True), user)


def has_unlock_role(lock, user, role):
    if role != IssueLockRoleChoices.ADMIN:
        return False
    return (
        ProjectMember.objects.filter(project_id=lock.project_id, member=user, role=ADMIN_ROLE, is_active=True).exists()
        or WorkspaceMember.objects.filter(
            workspace_id=lock.workspace_id, member=user, role=ADMIN_ROLE, is_active=True
        ).exists()
    )


def can_unlock(lock, user):
    """Whether `user` may release the lock: its holder, a named user, or a named role."""
    if user is None:
        return False
    if lock.locked_by_id == user.id or str(user.id) in [str(user_id) for user_id in lock.unlock_users]:
        return True
    return any(has_unlock_role(lock, user, role) for role in lock.unlock_roles)


def serialize_lock(lock, user=None):
    return {
        "issue_id": str(lock.issue_id),
        "locked_by": str(lock.locked_by_id),
        "locked_by_name": lock.locked_by.display_name,
        "locked_at": lock.created_at,
        "reason": lock.reason,
        "unlock_users": [str(user_id) for user_id in lock.unlock_users],
        "unlock_roles": list(lock.unlock_roles),
        "child_types": None if lock.child_types is None else [str(type_id) for type_id in lock.child_types],
        "can_edit": user is not None and lock.locked_by_id == user.id,
        "can_unlock": can_unlock(lock, user),
    }


# --------------------------------------------------------------------------
# Enforcement
# --------------------------------------------------------------------------


def _issue_pre_save(sender, instance, raw=False, **kwargs):
    if raw:
        return
    user = _acting_user()
    if user is None:
        return
    if instance._state.adding:
        # a new work item under a locked one
        check_can_place(instance.parent_id, instance.type_id, user)
        return
    check_unlocked(instance.id, user)
    old_parent = Issue.all_objects.filter(pk=instance.id).values_list("parent_id", flat=True).first()
    if instance.parent_id != old_parent:
        # moving it under a locked work item
        check_can_place(instance.parent_id, instance.type_id, user)


def _issue_pre_delete(sender, instance, **kwargs):
    check_unlocked(instance.id)


def _related_pre_write(sender, instance, raw=False, **kwargs):
    if raw:
        return
    if sender is IssuePropertyValue and instance.is_derived:
        return  # computed by the system, e.g. a roll-up over the locked children
    issue_id = getattr(instance, "issue_id", None)
    if issue_id:
        check_unlocked(issue_id)


def _guard_issues(items):
    """Bulk writes of work items: each one, and the parent it is moved or created under."""
    if _acting_user() is None or not IssueLock.objects.exists():
        return
    if isinstance(items, QuerySet):
        rows = list(items.values_list("id", "parent_id", "type_id"))
        new_ids = set()
    else:
        rows = [(item.id, item.parent_id, item.type_id) for item in items]
        new_ids = {item.id for item in items if item._state.adding}
    for issue_id in {issue_id for issue_id, _, _ in rows if issue_id not in new_ids}:
        check_unlocked(issue_id)
    for parent_id, type_id in {(parent_id, type_id) for _, parent_id, type_id in rows if parent_id}:
        check_can_place(parent_id, type_id)


def _guard_related(items):
    """Bulk writes of records hanging off work items (labels, assignees, values...)."""
    if _acting_user() is None or not IssueLock.objects.exists():
        return
    model = items.model if isinstance(items, QuerySet) else None
    if isinstance(items, QuerySet):
        rows = items.filter(is_derived=False) if model is IssuePropertyValue else items
        issue_ids = set(rows.values_list("issue_id", flat=True))
    else:
        issue_ids = {
            getattr(item, "issue_id", None)
            for item in items
            if not (isinstance(item, IssuePropertyValue) and item.is_derived)
        }
    for issue_id in issue_ids - {None}:
        check_unlocked(issue_id)


RELATED_MODELS = (
    IssueActivity,
    IssueAssignee,
    IssueLabel,
    IssueLink,
    IssueAttachment,
    IssuePropertyValue,
    FileAsset,
)


def connect_issue_lock_signals():
    pre_save.connect(_issue_pre_save, sender=Issue, dispatch_uid="issue_lock_issue_save")
    pre_delete.connect(_issue_pre_delete, sender=Issue, dispatch_uid="issue_lock_issue_delete")
    WRITE_GUARDS[Issue] = _guard_issues
    for model in RELATED_MODELS:
        WRITE_GUARDS[model] = _guard_related
        pre_save.connect(_related_pre_write, sender=model, dispatch_uid=f"issue_lock_save_{model.__name__}")
        pre_delete.connect(_related_pre_write, sender=model, dispatch_uid=f"issue_lock_delete_{model.__name__}")


# --------------------------------------------------------------------------
# Locking and unlocking
# --------------------------------------------------------------------------


class LockRequestError(serializers.ValidationError):
    """A lock request the API rejects; its message is written for the caller."""


def _validate_lock_request(issue, data):
    reason = data.get("reason") or ""
    if not isinstance(reason, str) or len(reason) > 255:
        raise LockRequestError({"reason": "reason must be text of at most 255 characters"})

    unlock_users = data.get("unlock_users") or []
    if not isinstance(unlock_users, list):
        raise LockRequestError({"unlock_users": "unlock_users must be a list of user ids"})
    try:
        user_ids = {str(uuid.UUID(str(user_id))) for user_id in unlock_users}
    except ValueError:
        raise LockRequestError({"unlock_users": "unlock_users must be a list of user ids"})
    members = {
        str(member_id)
        for member_id in WorkspaceMember.objects.filter(
            workspace_id=issue.workspace_id, member_id__in=user_ids, is_active=True
        ).values_list("member_id", flat=True)
    }
    if user_ids - members:
        raise LockRequestError({"unlock_users": "every user must be a member of the workspace"})

    unlock_roles = data.get("unlock_roles") or []
    if not isinstance(unlock_roles, list) or any(role not in IssueLockRoleChoices.values for role in unlock_roles):
        raise LockRequestError(
            {"unlock_roles": f"unlock_roles must be a list of {', '.join(IssueLockRoleChoices.values)}"}
        )

    child_types = data.get("child_types")
    if child_types is not None:
        if not isinstance(child_types, list):
            raise LockRequestError({"child_types": "child_types must be a list of work item type ids, or null"})
        try:
            type_ids = {str(uuid.UUID(str(type_id))) for type_id in child_types}
        except ValueError:
            raise LockRequestError({"child_types": "child_types must be a list of work item type ids, or null"})
        known = {
            str(type_id)
            for type_id in ProjectIssueType.objects.filter(
                project_id=issue.project_id, issue_type_id__in=type_ids
            ).values_list("issue_type_id", flat=True)
        }
        if type_ids - known:
            raise LockRequestError({"child_types": "every type must be a work item type of this project"})
        child_types = sorted(type_ids)

    return {
        "reason": reason,
        "unlock_users": sorted(user_ids),
        "unlock_roles": sorted(set(unlock_roles)),
        "child_types": child_types,
    }


def _record(issue, user, verb, old_value, new_value, comment):
    IssueActivity.objects.create(
        issue=issue,
        project_id=issue.project_id,
        workspace_id=issue.workspace_id,
        actor=user,
        verb=verb,
        field="lock",
        old_value=old_value,
        new_value=new_value,
        comment=comment,
        epoch=int(timezone.now().timestamp()),
    )


class LockConflict(Exception):
    def __init__(self, lock):
        super().__init__(lock)
        self.lock = lock


def acquire_lock(issue, user, data):
    """Lock `issue` for `user`, or update the settings of the user's own lock.

    Raises LockRequestError for bad settings, WorkItemLocked when a lock of someone else
    already holds it (on the item or from above) and LockConflict when another user's
    lock sits on the work item itself.
    """
    settings = _validate_lock_request(issue, data)
    with transaction.atomic():
        existing = (
            IssueLock.objects.select_for_update().filter(issue=issue).select_related("locked_by", "issue").first()
        )
        if existing is not None and existing.locked_by_id != user.id:
            raise LockConflict(existing)
        check_unlocked(issue.id, user)
        if existing is not None:
            for field, value in settings.items():
                setattr(existing, field, value)
            existing.save()
            return existing, False
        lock = IssueLock.objects.create(
            issue=issue, project_id=issue.project_id, workspace_id=issue.workspace_id, locked_by=user, **settings
        )
        _record(
            issue,
            user,
            "locked",
            None,
            settings["reason"] or "locked",
            f"locked the work item{_reason_text(settings['reason'])}",
        )
    return IssueLock.objects.select_related("locked_by", "issue").get(pk=lock.pk), True


def _reason_text(reason):
    return f": {reason}" if reason else ""


def release_lock(lock, user, reason=""):
    """Release `lock` (the caller checked `can_unlock`) and record who did it and why."""
    forced = lock.locked_by_id != user.id
    holder = lock.locked_by.display_name
    with transaction.atomic():
        lock.delete(soft=False)
        comment = f"unlocked the work item locked by {holder}" if forced else "unlocked the work item"
        _record(lock.issue, user, "unlocked", lock.reason or "locked", None, f"{comment}{_reason_text(reason)}")
