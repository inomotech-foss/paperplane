"""Custom work item properties: their definitions, options, and values.

Upstream also attaches one property to several types; this fork scopes a
property to a type through `workitem_type_id` on create or update instead.

Scope is chosen by which ids you supply: project_id plus workitem_type_id is
type-scoped, project_id alone is project-flat, neither is workspace-level. The
same rule applies to the option actions.

The *_value actions are the other half of the same subject -- defining a property
and setting it on a work item are one job -- and keeping them here avoids a
near-duplicate tool name that a model has to disambiguate on every call.
"""

from __future__ import annotations

import dataclasses
import json
from dataclasses import dataclass
from typing import Any, Literal, get_args

import requests
from fastmcp import FastMCP
from plane.errors.errors import HttpError
from plane.models.work_item_properties import (
    CreateWorkItemProperty,
    CreateWorkItemPropertyOption,
    CreateWorkItemPropertyValue,
    DateAttributeSettings,
    PropertySettings,
    PropertyType,
    RelationType,
    RichTextValue,
    TextAttributeSettings,
    UpdateWorkItemProperty,
    UpdateWorkItemPropertyOption,
    WorkItemProperty,
    WorkItemPropertyOption,
    WorkItemPropertyValueDetail,
)
from plane.models.work_item_types import WorkspaceWorkItemTypePropertyLink
from pydantic import ValidationError

from plane_mcp.attachments import HTTP_TIMEOUT
from plane_mcp.client import get_plane_client_context, v1_request
from plane_mcp.toolkit import (
    Action,
    build_annotations,
    build_description,
    coerce_list,
    missing,
    needs,
    one_of,
    opt,
    page_params,
    plan_gated,
    scoped,
    workspace_owns,
)

NAME = "workitem_property"
TITLE = "Work item properties"

# This fork adds the TABLE property type (rows of typed columns, such as the line items of an
# invoice), which plane-sdk does not know. The SDK models read the type as text and a value as
# any JSON, so a project with a table property still lists; tables are written over v1 directly.
TABLE = "TABLE"
WorkItemProperty.model_fields["property_type"].annotation = PropertyType | str


def _type_name(self: Any, value: PropertyType | str | None) -> str | None:
    """The SDK's serializer calls `.value`, which a TABLE type read as text does not have."""
    return getattr(value, "value", value) or None


# Swapped in place: the SDK's serializer is bound when the class is built, so
# without this every list holding a TABLE property failed to serialize.
_serializers = WorkItemProperty.__pydantic_decorators__.field_serializers
_serializers["serialize_property_type"] = dataclasses.replace(_serializers["serialize_property_type"], func=_type_name)
WorkItemProperty.model_rebuild(force=True)
WorkItemPropertyValueDetail.model_fields["value"].annotation = Any
WorkItemPropertyValueDetail.model_rebuild(force=True)
# The fork's API requires `name` on create (it keys the property), which the SDK model drops.
# derivation and derivation_config, which this fork adds, ride along the same way.
CreateWorkItemProperty.model_config["extra"] = "allow"
CreateWorkItemProperty.model_rebuild(force=True)
UpdateWorkItemProperty.model_config["extra"] = "allow"
UpdateWorkItemProperty.model_rebuild(force=True)

# A derived property takes its value from other properties instead of from people.
DERIVATIONS = ("NONE", "LOOKUP", "ROLLUP", "FORMULA")

PROPERTY_TYPES = (*(e.value for e in PropertyType), TABLE)
RELATION_TYPES = tuple(e.value for e in RelationType)
TEXT_FORMATS = get_args(TextAttributeSettings.model_fields["display_format"].annotation)
DATE_FORMATS = get_args(DateAttributeSettings.model_fields["display_format"].annotation)

ACTIONS = (
    Action(
        "list",
        (),
        ("project_id", "workitem_type_id", "cursor", "per_page"),
        note="no ids lists every workspace property in one call -- the fast path for PQL",
        read=True,
    ),
    Action("retrieve", ("workitem_property_id",), ("project_id", "workitem_type_id"), read=True),
    Action(
        "create",
        ("display_name", "property_type"),
        (
            "project_id",
            "workitem_type_id",
            "description",
            "relation_type",
            "is_required",
            "is_multi",
            "is_active",
            "default_value",
            "options",
            "display_format",
            "columns",
            "derivation",
            "derivation_config",
            "external_source",
            "external_id",
        ),
    ),
    Action(
        "update",
        ("workitem_property_id",),
        (
            "project_id",
            "workitem_type_id",
            "display_name",
            "property_type",
            "description",
            "relation_type",
            "is_required",
            "is_multi",
            "is_active",
            "default_value",
            "display_format",
            "columns",
            "derivation",
            "derivation_config",
            "external_source",
            "external_id",
        ),
        note="only the fields you pass are changed",
    ),
    Action("delete", ("workitem_property_id",), ("project_id", "workitem_type_id"), destructive=True),
    Action("list_options", ("property_id",), ("project_id",), read=True),
    Action("retrieve_option", ("property_id", "option_id"), ("project_id",), read=True),
    Action(
        "create_option",
        ("property_id", "name"),
        ("project_id", "description", "color", "is_default", "external_source", "external_id"),
    ),
    Action(
        "update_option",
        ("property_id", "option_id"),
        ("project_id", "name", "description", "color", "is_default", "external_source", "external_id"),
    ),
    Action("delete_option", ("property_id", "option_id"), ("project_id",), destructive=True),
    Action("get_value", ("project_id", "workitem_id", "property_id"), read=True),
    Action(
        "set_value",
        ("project_id", "workitem_id", "property_id"),
        ("value", "description_html", "rows", "external_source", "external_id"),
        note="upsert; pass value, or description_html for a rich text property, or rows for a "
        "TABLE property; for a multi-value property this replaces every existing value",
    ),
    Action("delete_value", ("project_id", "workitem_id", "property_id"), destructive=True),
)

FOOTER = (
    f"property_type is one of: {', '.join(PROPERTY_TYPES)}. "
    f"relation_type (for RELATION properties) is one of: {', '.join(RELATION_TYPES)}. "
    'A property id is what goes in a PQL cf["<id>"] filter; for OPTION properties the value is an option id. '
    'options takes a JSON array of {"name", "color", "is_default"} objects. '
    f"display_format is required by TEXT ({', '.join(TEXT_FORMATS)}) and "
    f"DATETIME ({', '.join(DATE_FORMATS)}) properties. "
    "A property lives with its type: where the workspace owns types, pass workitem_type_id "
    "without project_id and it is created in the workspace catalogue and associated for you. "
    "list resolves scope in this order: project_id + workitem_type_id is type-scoped (falling "
    "back to project-flat then workspace when empty), project_id alone is every property in the "
    "project, and neither is every workspace property. To filter by property name in PQL, call "
    "list with no ids -- one workspace-wide fetch beats iterating types -- then match "
    "display_name in memory to get the id for a cf[] condition. "
    "The *_value actions read and write a property on one work item: pass value in the type the "
    "property expects -- TEXT/URL/EMAIL/FILE as a string; DATETIME as a YYYY-MM-DD or "
    "YYYY-MM-DD HH:MM:SS string; DECIMAL as a number; BOOLEAN as true or false; OPTION and "
    "RELATION as an option or record id string, or an array of them when the property is "
    'multi-value. Send the value\'s own type, not a stringified form: "007" stays the text 007, '
    "whereas 7 is the number. "
    "A rich text property is a RELATION with relation_type RICH_TEXT. Write it with "
    "description_html (HTML, e.g. '<p>Notes</p>') instead of value; get_value returns the "
    "content in value_detail.description_html, and its value is only that content's storage id. "
    "A TABLE property holds rows of typed columns, such as the line items of an invoice. Create it "
    "with project_id and columns, a JSON array of "
    '{"key", "name", "type" (TEXT, DECIMAL, DATETIME, BOOLEAN or OPTION), "required", "options" '
    '(OPTION only), "formula" ({"multiply": [column keys]}, DECIMAL only, computed by the server)}; '
    "update replaces the columns the same way. Write its value with rows, a JSON array of "
    "{column key: value} objects (decimals as strings keep amounts exact); get_value returns the rows. "
    f"derivation ({', '.join(DERIVATIONS)}) makes a property computed by the server, read-only to "
    "people; it needs project_id and derivation_config, a JSON object. FORMULA multiplies DECIMAL "
    'properties: {"multiply": [2-5 property ids]}, on a DECIMAL property. ROLLUP aggregates '
    'descendants: {"source": property id, "function": e.g. sum, "scope": "children" or '
    '"descendants", "issue_type": work item type id to count only that type, "include_self": false}. '
    'LOOKUP shows an ancestor\'s value: {"source": property id or "item", "issue_type": ancestor '
    "type id}. NONE turns a computed property back into an ordinary one."
)

LEGACY = {
    "list_work_item_properties": "list",
    "retrieve_work_item_property": "retrieve",
    "create_work_item_property": "create",
    "update_work_item_property": "update",
    "delete_work_item_property": "delete",
    "list_work_item_property_options": "list_options",
    "retrieve_work_item_property_option": "retrieve_option",
    "create_work_item_property_option": "create_option",
    "update_work_item_property_option": "update_option",
    "delete_work_item_property_option": "delete_option",
    "get_work_item_property_value": "get_value",
    "set_work_item_property_value": "set_value",
    "delete_work_item_property_value": "delete_value",
}


@dataclass(frozen=True, slots=True)
class _Scope:
    """Where one property lives, resolved once from the ids the caller supplied."""

    namespace: Any
    suffix: str
    kwargs: dict[str, Any]
    id_kwarg: str

    def call(self, verb: str) -> Any:
        return getattr(self.namespace, verb + self.suffix)

    def target(self, property_id: str) -> dict[str, Any]:
        return {**self.kwargs, self.id_kwarg: property_id}


def _scope_of(client: Any, project_id: str, workitem_type_id: str) -> _Scope:
    """project_id with workitem_type_id is type-scoped, project_id alone is
    project-flat, neither is the workspace."""
    properties = client.work_item_properties
    if project_id and workitem_type_id:
        scope = {"project_id": project_id, "type_id": workitem_type_id}
        return _Scope(properties, "", scope, "workitem_property_id")
    if project_id:
        return _Scope(properties, "_project", {"project_id": project_id}, "property_id")
    return _Scope(client.workspace_work_item_properties, "", {}, "property_id")


def _settings(property_type: str, display_format: str) -> PropertySettings:
    """TEXT and DATETIME are the only types with settings, and both require one.

    The API rejects either type without a display_format, so an unset one falls
    back to the most common choice rather than failing the call.
    """
    if property_type == "TEXT":
        return TextAttributeSettings(display_format=display_format or "single-line")
    if property_type == "DATETIME":
        return DateAttributeSettings(display_format=display_format or "MMM dd, yyyy")
    return None


OPTIONS_SHAPE = 'options must be a JSON array of {"name", "color", "is_default"} objects'


def _options(options: str) -> list[CreateWorkItemPropertyOption] | None:
    """Parse the options array, raising ValueError with a correctable message.

    Silently returning None on malformed input created the property with no
    options at all and reported success -- the caller had no way to notice.
    """
    if not options:
        return None
    try:
        parsed = json.loads(options)
    except ValueError as exc:
        raise ValueError(f"{OPTIONS_SHAPE}; it is not valid JSON ({exc})") from exc
    if not isinstance(parsed, list):
        raise ValueError(f"{OPTIONS_SHAPE}; got {type(parsed).__name__}")
    try:
        return [CreateWorkItemPropertyOption(**item) for item in parsed]
    except (TypeError, ValidationError) as exc:
        raise ValueError(f"{OPTIONS_SHAPE}; one entry is unusable ({exc})") from exc


def _wants_rich_text(exc: HttpError) -> bool:
    """Plane's refusal of a rich text property sent `value` instead of description_html."""
    return exc.status_code == 400 and "Rich text value must be an object" in str(exc.response)


def _absent(exc: HttpError) -> bool:
    """Whether an error means "nothing here", as opposed to "the call failed".

    Only 404 is a fallback signal. Swallowing everything turned an expired token
    or a 500 into an empty list, which reads to a model as "no custom properties
    exist" -- and it then drops the `cf[]` filter it was about to build.
    """
    return exc.status_code == 404


def _link_to_type(client, workspace_slug: str, type_id: str, property_ids: list[str]) -> None:
    """Associate workspace properties with a workspace type."""
    client.workspace_work_item_types.properties.create(
        workspace_slug=workspace_slug,
        type_id=type_id,
        data=WorkspaceWorkItemTypePropertyLink(properties=property_ids),
    )


def _create_at_workspace(client, workspace_slug: str, type_id: str, data: CreateWorkItemProperty) -> WorkItemProperty:
    """Create a property in the workspace catalogue and associate it with its type."""
    if data.is_active is None:
        data = data.model_copy(update={"is_active": True})
    created = client.workspace_work_item_properties.create(workspace_slug=workspace_slug, data=data)
    _link_to_type(client, workspace_slug, type_id, [str(created.id)])
    return created


def _workspace_props_for_type(client, workspace_slug: str, type_id: str) -> list:
    """Workspace properties linked to a type. The link endpoint returns bare ids."""
    try:
        property_ids = client.workspace_work_item_types.properties.list(workspace_slug=workspace_slug, type_id=type_id)
        if not property_ids:
            return []
        wanted = {str(pid) for pid in property_ids}
        everything = client.workspace_work_item_properties.list(workspace_slug=workspace_slug)
        return [p for p in everything if str(p.id) in wanted]
    except HttpError as exc:
        if _absent(exc):
            return []
        raise


def _json_array(raw: str, what: str) -> list[Any]:
    """A JSON array argument, or ValueError naming it."""
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{what} is not valid JSON ({exc.msg})") from exc
    if not isinstance(parsed, list) or not all(isinstance(item, dict) for item in parsed):
        raise ValueError(f"{what} must be a JSON array of objects")
    return parsed


def _derivation(derivation: str, raw_config: str) -> dict[str, Any]:
    """derivation and its config as request fields, or ValueError naming what is wrong."""
    if not derivation:
        raise ValueError("derivation_config needs a derivation")
    if derivation == "NONE":
        return {"derivation": "NONE", "derivation_config": {}}
    if not raw_config:
        raise ValueError(f"a {derivation} property needs derivation_config")
    try:
        config = json.loads(raw_config)
    except json.JSONDecodeError as exc:
        raise ValueError(f"derivation_config is not valid JSON ({exc.msg})") from exc
    if not isinstance(config, dict):
        raise ValueError("derivation_config must be a JSON object")
    return {"derivation": derivation, "derivation_config": config}


def _v1(client: Any, method: str, path: str, body: dict[str, Any]) -> Any:
    """Send `body` to a v1 endpoint the SDK cannot express; a refusal comes back as an error text."""
    url, headers = v1_request(client, path)
    response = requests.request(method, url, headers=headers, json=body, timeout=HTTP_TIMEOUT)
    if response.status_code >= 400:
        return f"Error: Plane answered {response.status_code}: {response.text[:1000]}"
    return response.json() if response.content else None


def _table_property(client: Any, method: str, path: str, body: dict[str, Any]) -> WorkItemProperty | str:
    result = _v1(client, method, path, body)
    return result if isinstance(result, str) else WorkItemProperty.model_validate(result)


def register(mcp: FastMCP) -> None:
    @mcp.tool(
        name=NAME,
        description=build_description("Custom work item properties and their options.", ACTIONS, FOOTER),
        annotations=build_annotations(TITLE, ACTIONS),
    )
    @plan_gated("Work item properties")
    @scoped("work item properties")
    def workitem_property(
        action: Literal[
            "list",
            "retrieve",
            "create",
            "update",
            "delete",
            "list_options",
            "retrieve_option",
            "create_option",
            "update_option",
            "delete_option",
            "get_value",
            "set_value",
            "delete_value",
        ],
        project_id: str = "",
        workitem_id: str = "",
        workitem_type_id: str = "",
        workitem_property_id: str = "",
        property_id: str = "",
        option_id: str = "",
        display_name: str = "",
        property_type: str = "",
        relation_type: str = "",
        description: str = "",
        name: str = "",
        color: str = "",
        default_value: str = "",
        options: str = "",
        display_format: str = "",
        columns: str = "",
        derivation: str = "",
        derivation_config: str = "",
        rows: str = "",
        value: str | bool | int | float | list[str] = "",
        description_html: str = "",
        is_required: bool | None = None,
        is_multi: bool | None = None,
        is_active: bool | None = None,
        is_default: bool | None = None,
        external_source: str = "",
        external_id: str = "",
        cursor: str = "",
        per_page: int = 0,
    ) -> (
        WorkItemProperty
        | list[WorkItemProperty]
        | WorkItemPropertyOption
        | list[WorkItemPropertyOption]
        | list[str]
        | WorkItemPropertyValueDetail
        | list[WorkItemPropertyValueDetail]
        | dict[str, Any]
        | str
        | None
    ):
        client, workspace_slug = get_plane_client_context()

        if error := one_of("property_type", property_type, PROPERTY_TYPES):
            return error
        if error := one_of("relation_type", relation_type, RELATION_TYPES):
            return error
        if error := one_of("derivation", derivation, DERIVATIONS):
            return error
        derived: dict[str, Any] = {}
        if derivation or derivation_config:
            if action not in ("create", "update"):
                return "Error: derivation only applies to create and update."
            try:
                derived = _derivation(derivation, derivation_config)
            except ValueError as exc:
                return f"Error: {exc}."
            if not project_id:
                return "Error: a derived property lives in a project; pass project_id."

        properties = client.work_item_properties
        workspace_properties = client.workspace_work_item_properties
        scope = _scope_of(client, project_id, workitem_type_id)

        if action.endswith("_value"):
            if error := needs(action, project_id=project_id, workitem_id=workitem_id, property_id=property_id):
                return error
            values = properties.values
            target = {
                "workspace_slug": workspace_slug,
                "project_id": project_id,
                # SDK kwarg name; splatted straight into the values endpoint.
                "work_item_id": workitem_id,
                "property_id": property_id,
            }
            if action == "get_value":
                return values.retrieve(**target)
            if action == "set_value" and rows:
                if value != "" or description_html:
                    return "Error: pass rows for a TABLE property, not value or description_html."
                try:
                    table_rows = _json_array(rows, "rows")
                except ValueError as exc:
                    return f"Error: {exc}."
                result = _v1(
                    client,
                    "PUT",
                    f"workspaces/{workspace_slug}/projects/{project_id}/work-items/{workitem_id}/property-values/",
                    {property_id: table_rows},
                )
                if isinstance(result, str):
                    return result
                return {"property_id": property_id, "rows": (result or {}).get("values", {}).get(property_id)}
            if action == "set_value":
                # Compared against "" rather than tested for falsiness: `False`
                # and `0` are values a BOOLEAN or DECIMAL property can hold.
                if value != "" and description_html:
                    return "Error: pass value or description_html, not both."
                if value == "" and not description_html:
                    return missing(action, "value or description_html")
                # Plane takes a rich text value as an object, not a bare HTML string.
                try:
                    return values.create(
                        **target,
                        data=CreateWorkItemPropertyValue(
                            value=RichTextValue(description_html=description_html) if description_html else value,
                            external_id=opt(external_id),
                            external_source=opt(external_source),
                        ),
                    )
                except HttpError as exc:
                    if description_html or not _wants_rich_text(exc):
                        raise
                    return (
                        "Error: this is a rich text property -- send its content as description_html, "
                        "e.g. description_html='<p>Notes</p>', not as value."
                    )
            values.delete(**target)
            return None

        if action == "list":
            if not workitem_type_id and not project_id:
                return workspace_properties.list(workspace_slug=workspace_slug)
            if not project_id:
                return _workspace_props_for_type(client, workspace_slug, workitem_type_id)
            params = page_params(cursor, per_page)
            if not workitem_type_id:
                try:
                    return properties.list_project(workspace_slug=workspace_slug, project_id=project_id, params=params)
                except HttpError as exc:
                    if _absent(exc):
                        return []
                    raise
            scoped = properties.list(
                workspace_slug=workspace_slug,
                project_id=project_id,
                type_id=workitem_type_id,
                params=params,
            )
            if scoped:
                return scoped
            # A property created without a type association is invisible to the
            # type-scoped endpoint; widen before giving up.
            try:
                flat = properties.list_project(workspace_slug=workspace_slug, project_id=project_id, params=params)
                if flat:
                    return flat
            except HttpError as exc:
                if not _absent(exc):
                    raise
            return _workspace_props_for_type(client, workspace_slug, workitem_type_id)

        if action == "create":
            if error := needs(action, display_name=display_name, property_type=property_type):
                return error
            if property_type == TABLE:
                if error := needs(action, project_id=project_id, columns=columns):
                    return error
                try:
                    table_columns = _json_array(columns, "columns")
                except ValueError as exc:
                    return f"Error: {exc}."
                body: dict[str, Any] = {
                    "name": display_name,
                    "display_name": display_name,
                    "property_type": TABLE,
                    "settings": {"columns": table_columns},
                    "issue_type": workitem_type_id or None,
                }
                for key, field_value in (
                    ("is_required", is_required),
                    ("is_active", is_active),
                    ("external_source", opt(external_source)),
                    ("external_id", opt(external_id)),
                ):
                    if field_value is not None:
                        body[key] = field_value
                return _table_property(
                    client, "POST", f"workspaces/{workspace_slug}/projects/{project_id}/work-item-properties/", body
                )
            if columns:
                return "Error: columns only applies to a TABLE property."
            try:
                parsed_options = _options(options)
            except ValueError as exc:
                return f"Error: {exc}."
            data = CreateWorkItemProperty(
                **derived,
                name=display_name,
                display_name=display_name,
                property_type=PropertyType(property_type),
                relation_type=RelationType(relation_type) if relation_type else None,
                description=opt(description),
                is_required=is_required,
                default_value=coerce_list(default_value, split=False),
                settings=_settings(property_type, display_format),
                is_active=is_active,
                is_multi=is_multi,
                external_source=opt(external_source),
                external_id=opt(external_id),
                options=parsed_options,
            )
            if workitem_type_id and not project_id:
                return _create_at_workspace(client, workspace_slug, workitem_type_id, data)
            try:
                return scope.call("create")(workspace_slug=workspace_slug, **scope.kwargs, data=data)
            except HttpError as exc:
                if not (workitem_type_id and workspace_owns(exc)):
                    raise
                return _create_at_workspace(client, workspace_slug, workitem_type_id, data)

        if action in ("retrieve", "update", "delete"):
            if not workitem_property_id:
                return missing(action, "workitem_property_id")

            target = scope.target(workitem_property_id)

            if action == "retrieve":
                return scope.call("retrieve")(workspace_slug=workspace_slug, **target)

            if action == "update" and columns:
                if error := needs(action, project_id=project_id):
                    return error
                try:
                    table_columns = _json_array(columns, "columns")
                except ValueError as exc:
                    return f"Error: {exc}."
                body = {"settings": {"columns": table_columns}}
                if display_name:
                    body["display_name"] = display_name
                return _table_property(
                    client,
                    "PATCH",
                    f"workspaces/{workspace_slug}/projects/{project_id}/work-item-properties/{workitem_property_id}/",
                    body,
                )

            if action == "update":
                data = UpdateWorkItemProperty(
                    **derived,
                    display_name=opt(display_name),
                    property_type=PropertyType(property_type) if property_type else None,
                    relation_type=RelationType(relation_type) if relation_type else None,
                    description=opt(description),
                    is_required=is_required,
                    default_value=coerce_list(default_value, split=False),
                    settings=_settings(property_type, display_format),
                    is_active=is_active,
                    is_multi=is_multi,
                    external_source=opt(external_source),
                    external_id=opt(external_id),
                )
                return scope.call("update")(workspace_slug=workspace_slug, **target, data=data)

            scope.call("delete")(workspace_slug=workspace_slug, **target)
            return None

        if not property_id:
            return missing(action, "property_id")

        scoped_options = properties.options if project_id else workspace_properties.options
        option_scope: dict[str, Any] = {"project_id": project_id} if project_id else {}

        if action == "list_options":
            if project_id:
                return scoped_options.list(
                    workspace_slug=workspace_slug,
                    project_id=project_id,
                    property_id=property_id,
                    params=page_params(cursor, per_page),
                )
            return scoped_options.list(workspace_slug=workspace_slug, property_id=property_id)

        if action == "create_option":
            if not name:
                return missing(action, "name")
            return scoped_options.create(
                workspace_slug=workspace_slug,
                property_id=property_id,
                data=CreateWorkItemPropertyOption(
                    name=name,
                    description=opt(description),
                    color=opt(color),
                    is_default=is_default,
                    external_source=opt(external_source),
                    external_id=opt(external_id),
                ),
                **option_scope,
            )

        if not option_id:
            return missing(action, "option_id")

        if action == "retrieve_option":
            return scoped_options.retrieve(
                workspace_slug=workspace_slug, property_id=property_id, option_id=option_id, **option_scope
            )

        if action == "update_option":
            return scoped_options.update(
                workspace_slug=workspace_slug,
                property_id=property_id,
                option_id=option_id,
                data=UpdateWorkItemPropertyOption(
                    name=opt(name),
                    description=opt(description),
                    color=opt(color),
                    is_default=is_default,
                    external_source=opt(external_source),
                    external_id=opt(external_id),
                ),
                **option_scope,
            )

        scoped_options.delete(
            workspace_slug=workspace_slug, property_id=property_id, option_id=option_id, **option_scope
        )
        return None
