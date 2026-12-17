# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Third party imports
from rest_framework import serializers

# Module imports
from .base import BaseSerializer
from plane.db.models import Page
from plane.utils import page_metadata, page_quiz
from plane.utils.content_validator import validate_html_content
from plane.utils.page_metadata import CLASSIFICATION_CHOICES, PageMetadataField, PageOwnerSerializer


class PageSerializer(BaseSerializer):
    metadata = PageMetadataField(
        help_text="Document control fields: owner and classification. Part of the page's content"
    )
    owner = PageOwnerSerializer(
        write_only=True,
        required=False,
        allow_null=True,
        help_text="Sets metadata.owner: a member, a page (e.g. a role page) or text; null clears it",
    )
    classification = serializers.ChoiceField(
        choices=CLASSIFICATION_CHOICES,
        write_only=True,
        required=False,
        allow_null=True,
        help_text="Sets metadata.classification; null clears it",
    )
    managed = serializers.BooleanField(
        write_only=True,
        required=False,
        help_text="true marks the page managed by the calling bot user: locked for everyone else, "
        "written only with this bot's API token. false releases it. Bot users only",
    )

    class Meta:
        model = Page
        fields = [
            "id",
            "name",
            "description_html",
            "parent",
            "access",
            "color",
            "is_locked",
            "managed",
            "managed_by",
            "frozen_at",
            "archived_at",
            "view_props",
            "logo_props",
            "external_id",
            "external_source",
            "metadata",
            "owner",
            "classification",
            "workspace",
            "owned_by",
            "created_at",
            "updated_at",
            "created_by",
            "updated_by",
        ]
        read_only_fields = [
            "workspace",
            "owned_by",
            "managed_by",
            "frozen_at",
            "archived_at",
            "created_at",
            "updated_at",
            "created_by",
            "updated_by",
        ]

    def validate(self, data):
        # Validate description content for security
        if "description_html" in data and data["description_html"]:
            is_valid, error_msg, sanitized_html = validate_html_content(data["description_html"])
            if not is_valid:
                raise serializers.ValidationError({"error": "html content is not valid"})
            # Update the data with sanitized HTML if available
            if sanitized_html is not None:
                data["description_html"] = sanitized_html
            # quiz nodes need their ids before the live server or a browser sees the body
            data["description_html"] = page_quiz.ensure_ids(data["description_html"])

        return data

    def _apply_metadata(self, validated_data, current):
        """Moves owner/classification from validated_data into the page metadata."""
        update = {}
        for key in (page_metadata.OWNER, page_metadata.CLASSIFICATION):
            if key in validated_data:
                value = validated_data.pop(key)
                if key == page_metadata.OWNER and value is not None:
                    value = {name: (str(item) if name == "id" and item else item) for name, item in value.items()}
                update[key] = value
        if not update:
            return None
        content = page_metadata.content_of(current)
        content.update(update)
        return page_metadata.with_content(current, content[page_metadata.OWNER], content[page_metadata.CLASSIFICATION])

    def create(self, validated_data):
        metadata = self._apply_metadata(validated_data, {})
        if metadata is not None:
            validated_data["metadata"] = metadata
        return super().create(validated_data)

    def update(self, instance, validated_data):
        metadata = self._apply_metadata(validated_data, instance.metadata)
        if metadata is not None:
            validated_data["metadata"] = metadata
        return super().update(instance, validated_data)


class PageSnapshotSerializer(serializers.Serializer):
    name = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=255,
        help_text="Title of the snapshot; defaults to '<page name> - Snapshot <label or today's date>'",
    )
    label = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=100,
        help_text="What the snapshot is for, e.g. 'Management review 2026'; used in the default title",
    )
