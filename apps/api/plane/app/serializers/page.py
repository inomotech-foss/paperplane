# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Third party imports
from rest_framework import serializers
import base64

# Module imports
from .base import BaseSerializer
from .issue import AttachmentAttributesSerializer
from .user import UserLiteSerializer
from drf_spectacular.utils import extend_schema_field

from plane.utils import page_metadata, page_quiz
from plane.utils.openapi.fields import typed_json
from plane.utils.page_metadata import PageMetadataField, PageMetadataSerializer
from plane.utils.page_order import next_sort_order
from plane.utils.content_validator import (
    validate_binary_data,
    validate_html_content,
)
from plane.db.models import (
    FileAsset,
    Page,
    PageLabel,
    Label,
    ProjectPage,
    Project,
    PageVersion,
    PageComment,
    PageCommentReaction,
)


def clean_description_html(value):
    if not value:
        return value
    is_valid, error_message, sanitized_html = validate_html_content(value)
    if not is_valid:
        raise serializers.ValidationError(error_message)
    return sanitized_html if sanitized_html is not None else value


def decode_description_binary(value):
    """Decodes base64 Yjs state and rejects data that does not look like a document."""
    if not value:
        return value
    try:
        binary_data = base64.b64decode(value)
    except Exception:
        raise serializers.ValidationError("Failed to decode base64 data")
    is_valid, error_message = validate_binary_data(binary_data)
    if not is_valid:
        raise serializers.ValidationError(f"Invalid binary data: {error_message}")
    return binary_data


class PageSerializer(BaseSerializer):
    is_favorite = serializers.BooleanField(read_only=True)
    labels = serializers.ListField(
        child=serializers.PrimaryKeyRelatedField(queryset=Label.objects.all()),
        write_only=True,
        required=False,
    )
    # Many to many
    label_ids = serializers.ListField(child=serializers.UUIDField(), read_only=True)
    project_ids = serializers.ListField(child=serializers.UUIDField(), read_only=True)
    metadata = PageMetadataField()

    class Meta:
        model = Page
        fields = [
            "id",
            "name",
            "owned_by",
            "access",
            "color",
            "labels",
            "parent",
            "sort_order",
            "is_favorite",
            "is_locked",
            "managed_by",
            "frozen_at",
            "archived_at",
            "workspace",
            "created_at",
            "updated_at",
            "created_by",
            "updated_by",
            "view_props",
            "logo_props",
            "label_ids",
            "project_ids",
            "metadata",
        ]
        # metadata (owner, classification) changes through the page metadata endpoint only
        # managed_by and frozen_at change through API v1 (managed) and snapshots only, see plane.utils.page_control
        read_only_fields = [
            "workspace",
            "owned_by",
            "archived_at",
            "created_by",
            "updated_by",
            "metadata",
            "managed_by",
            "frozen_at",
        ]

    def create(self, validated_data):
        labels = validated_data.pop("labels", None)
        project_id = self.context["project_id"]
        owned_by_id = self.context["owned_by_id"]
        description_json = self.context["description_json"]
        description_binary = self.context["description_binary"]
        description_html = self.context["description_html"]

        # Get the workspace id from the project
        project = Project.objects.get(pk=project_id)
        if "sort_order" not in validated_data:
            parent = validated_data.get("parent")
            validated_data["sort_order"] = next_sort_order(project_id, parent.id if parent else None)

        # Create the page
        page = Page.objects.create(
            **validated_data,
            description_json=description_json,
            description_binary=description_binary,
            description_html=description_html,
            owned_by_id=owned_by_id,
            workspace_id=project.workspace_id,
        )

        # Create the project page
        ProjectPage.objects.create(
            workspace_id=page.workspace_id,
            project_id=project_id,
            page_id=page.id,
            created_by_id=page.created_by_id,
            updated_by_id=page.updated_by_id,
        )

        # Create page labels
        if labels is not None:
            PageLabel.objects.bulk_create(
                [
                    PageLabel(
                        label=label,
                        page=page,
                        workspace_id=page.workspace_id,
                        created_by_id=page.created_by_id,
                        updated_by_id=page.updated_by_id,
                    )
                    for label in labels
                ],
                batch_size=10,
            )
        return page

    def update(self, instance, validated_data):
        labels = validated_data.pop("labels", None)
        if labels is not None:
            PageLabel.objects.filter(page=instance).delete()
            PageLabel.objects.bulk_create(
                [
                    PageLabel(
                        label=label,
                        page=instance,
                        workspace_id=instance.workspace_id,
                        created_by_id=instance.created_by_id,
                        updated_by_id=instance.updated_by_id,
                    )
                    for label in labels
                ],
                batch_size=10,
            )

        return super().update(instance, validated_data)


class PageDetailSerializer(PageSerializer):
    description_html = serializers.CharField(allow_blank=True)

    class Meta(PageSerializer.Meta):
        fields = PageSerializer.Meta.fields + ["description_html"]

    def validate_description_html(self, value):
        # quiz nodes need their ids before the live server or a browser sees the body
        return page_quiz.ensure_ids(clean_description_html(value))


class PageUpdateSerializer(PageDetailSerializer):
    """Moves go through the position endpoint, which checks for cycles and renumbers siblings."""

    class Meta(PageDetailSerializer.Meta):
        read_only_fields = PageDetailSerializer.Meta.read_only_fields + ["parent", "sort_order"]


class PagePositionSerializer(serializers.Serializer):
    parent = serializers.UUIDField(allow_null=True)
    before = serializers.UUIDField(required=False, allow_null=True, help_text="Place the page before this sibling")
    after = serializers.UUIDField(required=False, allow_null=True, help_text="Place the page after this sibling")

    def validate(self, attrs):
        if attrs.get("before") and attrs.get("after"):
            raise serializers.ValidationError("Pass either before or after, not both")
        return attrs


class PageOrderSerializer(serializers.ModelSerializer):
    class Meta:
        model = Page
        fields = ["id", "parent", "sort_order"]
        read_only_fields = fields


class PagePositionResponseSerializer(serializers.Serializer):
    pages = PageOrderSerializer(many=True, help_text="Every page whose parent or sort order changed")


class PageQuerySerializer(BaseSerializer):
    """Compact page shape for the editor's query block, which renders nothing
    but a link, an icon, an owner and a timestamp."""

    label_ids = serializers.ListField(child=serializers.UUIDField(), read_only=True)
    project_ids = serializers.ListField(child=serializers.UUIDField(), read_only=True)

    class Meta:
        model = Page
        fields = [
            "id",
            "name",
            "logo_props",
            "parent",
            "owned_by",
            "updated_at",
            "label_ids",
            "project_ids",
        ]
        read_only_fields = fields


class PageVersionSerializer(BaseSerializer):
    class Meta:
        model = PageVersion
        fields = [
            "id",
            "workspace",
            "page",
            "last_saved_at",
            "owned_by",
            "created_at",
            "updated_at",
            "created_by",
            "updated_by",
        ]
        read_only_fields = ["workspace", "page"]


class PageVersionDetailSerializer(BaseSerializer):
    metadata = PageMetadataField()
    metadata_display = serializers.SerializerMethodField(
        help_text="The version's owner and classification, resolved for display"
    )

    class Meta:
        model = PageVersion
        fields = [
            "id",
            "workspace",
            "page",
            "last_saved_at",
            "description_binary",
            "description_html",
            "description_json",
            "metadata",
            "metadata_display",
            "owned_by",
            "created_at",
            "updated_at",
            "created_by",
            "updated_by",
        ]
        read_only_fields = ["workspace", "page"]

    @extend_schema_field(PageMetadataSerializer)
    def get_metadata_display(self, version):
        request = self.context.get("request")
        user = getattr(request, "user", None)
        return page_metadata.display(version.metadata, workspace_id=version.workspace_id, user=user)


class PageBinaryUpdateSerializer(serializers.Serializer):
    """Serializer for updating page binary description with validation"""

    description_binary = serializers.CharField(required=False, allow_blank=True)
    description_html = serializers.CharField(required=False, allow_blank=True)
    description_json = serializers.JSONField(required=False, allow_null=True)
    # The generation of the document the binary was taken from. A save of an older
    # generation is refused: the body was replaced outside the editor since.
    description_generation = serializers.IntegerField(required=False, min_value=0, write_only=True)

    def validate_description_binary(self, value):
        return decode_description_binary(value)

    def validate_description_html(self, value):
        return clean_description_html(value)

    def update(self, instance, validated_data):
        """Update the page instance with validated data"""
        if "description_binary" in validated_data:
            instance.description_binary = validated_data.get("description_binary")

        if "description_html" in validated_data:
            instance.description_html = validated_data.get("description_html")

        if "description_json" in validated_data:
            instance.description_json = validated_data.get("description_json")

        instance.save()
        return instance


class PageCommentReactionSerializer(BaseSerializer):
    class Meta:
        model = PageCommentReaction
        fields = "__all__"
        read_only_fields = [
            "workspace",
            "comment",
            "actor",
            "deleted_at",
        ]


class PageCommentSerializer(BaseSerializer):
    actor_detail = UserLiteSerializer(read_only=True, source="actor")
    resolved_by_detail = UserLiteSerializer(read_only=True, source="resolved_by")
    comment_reactions = PageCommentReactionSerializer(read_only=True, many=True, source="page_comment_reactions")

    class Meta:
        model = PageComment
        fields = [
            "id",
            "page",
            "workspace",
            "parent",
            "anchor_id",
            "comment_html",
            "comment_json",
            "comment_stripped",
            "actor",
            "actor_detail",
            "comment_reactions",
            "is_resolved",
            "resolved_at",
            "resolved_by",
            "resolved_by_detail",
            "edited_at",
            "external_id",
            "external_source",
            "created_by",
            "updated_by",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "workspace",
            "page",
            "actor",
            "comment_stripped",
            "is_resolved",
            "resolved_at",
            "resolved_by",
            "edited_at",
            "created_by",
            "updated_by",
            "created_at",
            "updated_at",
        ]

    def validate_parent(self, parent):
        page_id = self.instance.page_id if self.instance else self.context.get("page_id")
        if parent is not None and str(parent.page_id) != str(page_id):
            raise serializers.ValidationError("The parent comment belongs to another page.")
        return parent

    def validate(self, attrs):
        if "comment_html" in attrs and attrs["comment_html"]:
            is_valid, error_msg, sanitized_html = validate_html_content(attrs["comment_html"])
            if not is_valid:
                raise serializers.ValidationError({"comment_html": "HTML content is not valid"})
            if sanitized_html is not None:
                attrs["comment_html"] = sanitized_html
        return attrs


class PageAttachmentSerializer(BaseSerializer):
    asset_url = serializers.CharField(read_only=True)
    attributes = typed_json(AttachmentAttributesSerializer)(required=False)

    class Meta:
        model = FileAsset
        fields = "__all__"
        read_only_fields = [
            "created_by",
            "updated_by",
            "created_at",
            "updated_at",
            "workspace",
            "project",
            "page",
        ]
