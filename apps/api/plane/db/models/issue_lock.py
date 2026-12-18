# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Django imports
from django.conf import settings
from django.db import models

# Module imports
from .project import ProjectBaseModel


class IssueLockRoleChoices(models.TextChoices):
    """Roles whose members may release any lock that names them."""

    ADMIN = "admin", "Admins of the project or workspace"


class IssueLock(ProjectBaseModel):
    """A work item held by one user (often a service user, e.g. an invoicing system).

    While a work item is locked, only `locked_by` can change it and the work items below
    it that the lock covers (`child_types`), with their fields, links and attachments.
    Everyone else gets a 423. Comments stay open. The lock is released by `locked_by`, by
    the users in `unlock_users`, or by members with one of the `unlock_roles`. It is a
    separate record, not a state: a work item keeps moving through its states while it is
    locked.
    """

    issue = models.OneToOneField("db.Issue", on_delete=models.CASCADE, related_name="lock")
    locked_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="issue_locks")
    reason = models.CharField(max_length=255, blank=True, default="")
    # user ids (as strings) who may release the lock besides locked_by
    unlock_users = models.JSONField(default=list, blank=True)
    # IssueLockRoleChoices values whose members may release it
    unlock_roles = models.JSONField(default=list, blank=True)
    # the work item types below the locked one that the lock covers, e.g. only the lines
    # of an invoice and not the tasks under it; null covers every work item below
    child_types = models.JSONField(null=True, blank=True, default=None)

    class Meta:
        verbose_name = "Work Item Lock"
        verbose_name_plural = "Work Item Locks"
        db_table = "issue_locks"
        ordering = ("-created_at",)

    def __str__(self):
        return f"{self.issue_id} locked by {self.locked_by_id}"
