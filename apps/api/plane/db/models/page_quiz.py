# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Acknowledgement and quiz blocks of pages: their settings and the attempts people make.

The questions and options are page content (quiz-*-component nodes, see
plane.utils.page_quiz), so they are versioned and approved like any other
text. What is not content lives here:

- PageQuizKey: the settings of one block, the answer key and who is expected
  to take it. Only quiz managers (page owner, project admins, page approvers)
  read or write it, and it never enters the page body, a version or the PDF.
  Each save is a new revision; the highest revision is the current one.
- PageQuizAttempt: one confirmation or one marked attempt, recorded against
  the page version it was made on. It is the evidence, so it is append-only,
  and the version it names is frozen (see page_approval.frozen_version_ids).

Both CASCADE with the page, so they are soft-deleted and restored with it,
and RESTRICT on versions and keys, so neither can be removed under them.
"""

from django.conf import settings
from django.db import models

from .base import BaseModel


class _AppendOnly:
    """Rows are records: written once, never changed. Deleting the page still removes them, in bulk.

    The one change allowed is the soft delete the page's deletion cascades to
    its rows (bgtasks.deletion_task saves each row with deleted_at set), so
    they come back when the page is restored.
    """

    MUTABLE_FIELDS = {"deleted_at", "updated_at", "updated_by_id"}

    def save(self, *args, **kwargs):
        if not self._state.adding:
            stored = type(self).all_objects.filter(pk=self.pk).values().first()
            changed = [
                field.attname
                for field in self._meta.concrete_fields
                if field.attname not in self.MUTABLE_FIELDS
                and (stored is None or stored[field.attname] != getattr(self, field.attname))
            ]
            if changed:
                raise ValueError(f"{type(self).__name__} rows cannot be changed")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError(f"{type(self).__name__} rows cannot be deleted")


class PageQuizKey(_AppendOnly, BaseModel):
    """One revision of a block's settings: the answer key and the people expected to take it.

    Not page content: changing it needs no new approval. created_by and
    created_at say who changed it and when.
    """

    workspace = models.ForeignKey("db.Workspace", on_delete=models.CASCADE, related_name="page_quiz_keys")
    project = models.ForeignKey("db.Project", on_delete=models.CASCADE, related_name="page_quiz_keys")
    page = models.ForeignKey("db.Page", on_delete=models.CASCADE, related_name="quiz_keys")
    # the data-id of the quiz-block-component
    block_id = models.CharField(max_length=64)
    # 1, 2, ... per (page, block_id)
    revision = models.PositiveIntegerField()
    # {question data-id: option data-id}; empty for an acknowledgement
    answers = models.JSONField(default=dict, blank=True)
    # ids of the users who must confirm or pass; empty means every project member (role member or admin)
    expected_users = models.JSONField(default=list, blank=True)

    class Meta:
        verbose_name = "Page Quiz Key"
        verbose_name_plural = "Page Quiz Keys"
        db_table = "page_quiz_keys"
        ordering = ("-revision",)
        constraints = [
            models.UniqueConstraint(fields=["page", "block_id", "revision"], name="page_quiz_key_unique_revision")
        ]

    def __str__(self):
        return f"{self.page_id} {self.block_id} rev {self.revision}"


class PageQuizAttempt(_AppendOnly, BaseModel):
    """A confirmation (acknowledgement block) or a marked attempt (quiz block)."""

    ACKNOWLEDGEMENT = "acknowledgement"
    QUIZ = "quiz"
    KIND_CHOICES = ((ACKNOWLEDGEMENT, "Acknowledgement"), (QUIZ, "Quiz"))

    workspace = models.ForeignKey("db.Workspace", on_delete=models.CASCADE, related_name="page_quiz_attempts")
    project = models.ForeignKey("db.Project", on_delete=models.CASCADE, related_name="page_quiz_attempts")
    page = models.ForeignKey("db.Page", on_delete=models.CASCADE, related_name="quiz_attempts")
    block_id = models.CharField(max_length=64)
    kind = models.CharField(max_length=16, choices=KIND_CHOICES)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="page_quiz_attempts"
    )
    # "Name <email>" at the time, so the record still names the person once the user is gone
    user_display = models.CharField(max_length=255)
    version = models.ForeignKey("db.PageVersion", on_delete=models.RESTRICT, related_name="quiz_attempts")
    # what the version rested on: "approved", "baseline", or "" when approvals are off
    in_force_kind = models.CharField(max_length=16, blank=True, default="")
    # PageApproval.revision of the version when it was in force (0 for a baseline)
    revision = models.PositiveIntegerField(null=True, blank=True)
    # the key revision the attempt was marked with; null for an acknowledgement
    key = models.ForeignKey(PageQuizKey, on_delete=models.RESTRICT, null=True, blank=True, related_name="attempts")
    # {question id: chosen option id}
    answers = models.JSONField(default=dict, blank=True)
    # ids of the questions answered wrong
    wrong = models.JSONField(default=list, blank=True)
    score = models.PositiveSmallIntegerField(null=True, blank=True)
    total = models.PositiveSmallIntegerField(null=True, blank=True)
    # copied from the block's pass-mark in that version
    pass_mark = models.PositiveSmallIntegerField(null=True, blank=True)
    # true for every acknowledgement
    passed = models.BooleanField()

    class Meta:
        verbose_name = "Page Quiz Attempt"
        verbose_name_plural = "Page Quiz Attempts"
        db_table = "page_quiz_attempts"
        ordering = ("-created_at",)
        indexes = [
            models.Index(fields=["page", "block_id", "user", "-created_at"], name="page_quiz_attempt_user_idx"),
            models.Index(fields=["project", "-created_at"], name="page_quiz_attempt_project_idx"),
        ]

    def __str__(self):
        return f"{self.page_id} {self.block_id} {self.user_display}"
