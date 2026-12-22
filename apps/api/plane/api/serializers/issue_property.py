# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Django imports
from django.db import transaction

# Third party imports
from rest_framework import serializers

# Module imports
from .base import BaseSerializer
from plane.db.models import (
    IssueProperty,
    IssuePropertyOption,
    IssueType,
    ProjectIssueType,
    PropertyTypeChoices,
)
from plane.utils.derived_properties import validate_derivation
from plane.utils.property_table import validate_table_settings

# fields whose change needs the derivation settings checked again
DERIVATION_FIELDS = ("derivation", "derivation_config", "property_type", "relation_type", "is_multi", "is_required")


class IssuePropertyOptionSerializer(BaseSerializer):
    """
    Serializer for issue property options.

    Options are the selectable values for OPTION issue
    properties. Uniqueness of the option name is enforced per property.
    """

    class Meta:
        model = IssuePropertyOption
        fields = "__all__"
        read_only_fields = [
            "id",
            "workspace",
            "project",
            "property",
            "created_by",
            "updated_by",
            "created_at",
            "updated_at",
            "deleted_at",
        ]


class IssuePropertySerializer(BaseSerializer):
    """
    Serializer for issue properties (work item custom fields).

    Includes the nested read-only list of options. On create, options for
    OPTION properties can be supplied inline through the
    `options` field handled by the view.

    `issue_types` lists the work item types the property is scoped to; empty
    means every type. `issue_type` is the first of them. Setting `issue_type`
    to another type scopes the property to that type alone.
    """

    options = IssuePropertyOptionSerializer(many=True, read_only=True)
    issue_types = serializers.PrimaryKeyRelatedField(many=True, required=False, queryset=IssueType.objects.all())

    def validate(self, data):
        property_type = data.get("property_type")
        if self.instance is None and not property_type:
            raise serializers.ValidationError("property_type is required")
        if self.instance is not None and property_type and property_type != self.instance.property_type:
            raise serializers.ValidationError("property_type cannot be changed once created")

        effective_type = property_type or (self.instance.property_type if self.instance is not None else None)
        if effective_type == PropertyTypeChoices.TABLE:
            if data.get("is_multi"):
                raise serializers.ValidationError({"is_multi": "A table property holds rows, not several values"})
            if self.instance is None or "settings" in data:
                # rejects bad columns with a ValidationError on settings
                data["settings"] = validate_table_settings(data.get("settings", {}))

        project_id = self.context.get("project_id")
        if "issue_types" in data:
            data.pop("issue_type", None)
            self._validate_issue_types("issue_types", data["issue_types"], project_id)
        elif "issue_type" in data:
            issue_type = data.pop("issue_type")
            self._validate_issue_types("issue_type", [issue_type] if issue_type else [], project_id)
            # a client that only knows `issue_type` sends the first type back unchanged: keep the others
            if self.instance is None or issue_type != self.instance.issue_type:
                data["issue_types"] = [issue_type] if issue_type else []

        # where the values come from: set by people, inherited, looked up or rolled up
        if project_id is not None and (self.instance is None or any(field in data for field in DERIVATION_FIELDS)):
            # rejects a bad setting with a ValidationError on derivation_config
            data["derivation_config"] = validate_derivation(project_id, data, self.instance)
        return data

    @staticmethod
    def _validate_issue_types(field, issue_types, project_id):
        if project_id is None:
            return
        wanted = {issue_type.pk for issue_type in issue_types}
        linked = ProjectIssueType.objects.filter(project_id=project_id, issue_type_id__in=wanted)
        if set(linked.values_list("issue_type_id", flat=True)) != wanted:
            raise serializers.ValidationError(f"{field} is not valid for this project")

    @transaction.atomic
    def create(self, validated_data):
        if not validated_data.get("display_name"):
            validated_data["display_name"] = validated_data.get("name")
        issue_types = validated_data.pop("issue_types", [])
        issue_property = super().create(validated_data)
        issue_property.set_issue_types(issue_types)
        return issue_property

    @transaction.atomic
    def update(self, instance, validated_data):
        issue_types = validated_data.pop("issue_types", None)
        issue_property = super().update(instance, validated_data)
        if issue_types is not None:
            issue_property.set_issue_types(issue_types)
        return issue_property

    class Meta:
        model = IssueProperty
        exclude = ["other_issue_types"]
        read_only_fields = [
            "id",
            "workspace",
            "project",
            "created_by",
            "updated_by",
            "created_at",
            "updated_at",
            "deleted_at",
        ]
        extra_kwargs = {"display_name": {"required": False}}


class IssuePropertyValueRequestSerializer(serializers.Serializer):
    """
    Request body for the bulk property-value replace endpoint.

    The body is a mapping of property id to a scalar value (or a list of
    values for multi-select properties), e.g.
    `{"<property_id>": 500000, "<other_property_id>": ["CONNECT"]}`.
    """

    def to_internal_value(self, data):
        if not isinstance(data, dict):
            raise serializers.ValidationError("Expected a mapping of property id to value")
        return data
