# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Acknowledgement and quiz block payloads, shared by the app API and API v1.

The answer key appears only in PageQuizKeySerializer, which the views send to
quiz managers alone. Attempts carry the answers the person gave and which
questions were wrong, never the right options.
"""

from rest_framework import serializers

from plane.db.models import PageQuizAttempt, PageQuizKey
from plane.utils import page_quiz

KIND_CHOICES = PageQuizAttempt.KIND_CHOICES


class PageQuizAttemptSerializer(serializers.ModelSerializer):
    key_revision = serializers.IntegerField(
        source="key.revision", allow_null=True, default=None, help_text="The key revision the attempt was marked with"
    )

    class Meta:
        model = PageQuizAttempt
        fields = [
            "id",
            "page",
            "block_id",
            "kind",
            "user",
            "user_display",
            "version",
            "in_force_kind",
            "revision",
            "key_revision",
            "answers",
            "wrong",
            "score",
            "total",
            "pass_mark",
            "passed",
            "created_at",
        ]
        read_only_fields = fields
        extra_kwargs = {
            "user_display": {"help_text": "Name and email at the time, kept when the user is gone"},
            "version": {"help_text": "The page version the attempt was made on"},
            "in_force_kind": {
                "help_text": "approved or baseline when the version was in force; empty without approvals"
            },
            "revision": {
                "help_text": "The approval revision of the version (0 for a baseline); null without approvals"
            },
            "answers": {"help_text": "Question id to the option id chosen; empty for a confirmation"},
            "wrong": {"help_text": "Ids of the questions answered wrong. The right options are never returned"},
            "passed": {"help_text": "Always true for a confirmation"},
        }


class PageQuizAttemptRequestSerializer(serializers.Serializer):
    version_id = serializers.UUIDField(
        required=False,
        allow_null=True,
        default=None,
        help_text="The version the person saw. With approvals on it must be the version in force",
    )
    answers = serializers.DictField(
        child=serializers.CharField(),
        required=False,
        default=dict,
        help_text="Question id to option id, one per question. Leave out for an acknowledgement",
    )


class PageQuizKeySerializer(serializers.ModelSerializer):
    class Meta:
        model = PageQuizKey
        fields = ["id", "block_id", "revision", "answers", "expected_users", "created_by", "created_at"]
        read_only_fields = fields
        extra_kwargs = {
            "answers": {"help_text": "Question id to the id of its right option"},
            "expected_users": {"help_text": "Ids of the people who must confirm or pass; empty means every member"},
            "created_by": {"help_text": "Who saved this revision"},
        }


class PageQuizKeyStateSerializer(serializers.Serializer):
    block_id = serializers.CharField()
    kind = serializers.ChoiceField(choices=KIND_CHOICES, allow_null=True, help_text="null when the block is gone")
    key = PageQuizKeySerializer(allow_null=True, help_text="The current revision; null before the first save")
    key_complete = serializers.BooleanField(
        allow_null=True,
        help_text="The key covers every question of the version attempts go to; null for an acknowledgement",
    )
    draft_key_complete = serializers.BooleanField(
        allow_null=True, help_text="The key covers every question of the current draft; null for an acknowledgement"
    )
    history = PageQuizKeySerializer(many=True, help_text="Every revision, newest first, with history=true")


class PageQuizKeyUpdateSerializer(serializers.Serializer):
    answers = serializers.DictField(
        child=serializers.CharField(),
        required=False,
        help_text="Question id to the id of its right option. Left out: kept as it was",
    )
    expected_users = serializers.ListField(
        child=serializers.UUIDField(),
        required=False,
        help_text="Users who must confirm or pass; empty means every project member. Left out: kept as it was",
    )


class PageQuizStatusRowSerializer(serializers.Serializer):
    user_id = serializers.UUIDField()
    user_display = serializers.CharField(allow_blank=True)
    is_active = serializers.BooleanField(help_text="Still an active project member or admin")
    status = serializers.ChoiceField(
        choices=page_quiz.STATUS_CHOICES,
        help_text="current: confirmed or passed on the version in force (or an editorial revision since); "
        "outdated: on an earlier version; missing: never",
    )
    confirmed_version = serializers.UUIDField(allow_null=True, help_text="Version of the latest confirmation or pass")
    confirmed_revision = serializers.IntegerField(allow_null=True)
    confirmed_at = serializers.DateTimeField(allow_null=True)
    first_passed_at = serializers.DateTimeField(allow_null=True)
    best_score = serializers.IntegerField(allow_null=True)
    total = serializers.IntegerField(allow_null=True)
    attempts = serializers.IntegerField()
    last_attempt_at = serializers.DateTimeField(allow_null=True)


class PageQuizBlockSerializer(serializers.Serializer):
    block_id = serializers.CharField()
    kind = serializers.ChoiceField(choices=KIND_CHOICES)
    question_count = serializers.IntegerField()
    pass_mark = serializers.IntegerField(allow_null=True, help_text="Right answers needed to pass; null when no quiz")
    key_complete = serializers.BooleanField(allow_null=True, help_text="Managers only; null otherwise")
    current = serializers.IntegerField(allow_null=True, help_text="People current; managers only")
    outdated = serializers.IntegerField(allow_null=True, help_text="People outdated; managers only")
    missing = serializers.IntegerField(allow_null=True, help_text="People missing; managers only")


class PageQuizStateSerializer(serializers.Serializer):
    """A block as the current user meets it: what they may do and where they stand."""

    block_id = serializers.CharField()
    kind = serializers.ChoiceField(choices=KIND_CHOICES)
    question_count = serializers.IntegerField()
    pass_mark = serializers.IntegerField(allow_null=True)
    in_version = serializers.BooleanField(
        help_text="The block is in the version attempts go to; false for a block only in the draft"
    )
    version_id = serializers.UUIDField(
        allow_null=True,
        help_text="The version attempts go to: the version in force, or the one holding the current body",
    )
    in_force_kind = serializers.CharField(allow_blank=True)
    revision = serializers.IntegerField(allow_null=True)
    can_take = serializers.BooleanField()
    take_blocked_reason = serializers.CharField(allow_null=True, help_text="Error code of why can_take is false")
    can_manage = serializers.BooleanField(help_text="May see everyone's results and the answer key")
    key_complete = serializers.BooleanField(allow_null=True, help_text="Managers only; null otherwise")
    my_status = PageQuizStatusRowSerializer(allow_null=True)
    my_last_attempt = PageQuizAttemptSerializer(allow_null=True)


class PageQuizReportRowSerializer(PageQuizStatusRowSerializer):
    page_id = serializers.UUIDField()
    page_name = serializers.CharField(allow_blank=True)
    project_id = serializers.UUIDField(allow_null=True)
    block_id = serializers.CharField()
    kind = serializers.ChoiceField(choices=KIND_CHOICES)


def key_state(page, project_id, block_id, history=False):
    """The settings of a block for a manager, and whether the key covers it."""
    block = page_quiz.find_block(page_quiz.source_html(page, project_id), block_id)
    draft = page_quiz.find_block(page.description_html, block_id)
    key = page_quiz.current_key(page.id, block_id)
    reference = block or draft
    return PageQuizKeyStateSerializer(
        {
            "block_id": str(block_id),
            "kind": reference.kind if reference else None,
            "key": key,
            "key_complete": page_quiz.key_complete(block, key),
            "draft_key_complete": page_quiz.key_complete(draft, key),
            "history": list(page_quiz.key_history(page.id, block_id)) if history else [],
        }
    ).data
