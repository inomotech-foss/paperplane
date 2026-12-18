# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Shared validation and serialization helpers for issue properties.

Used by both the public v1 API (``plane.api``) and the internal app API
(``plane.app``) so the two surfaces stay behaviorally identical.
"""

# Python imports
import re
import uuid
from datetime import timedelta
from decimal import Decimal, InvalidOperation

# Django imports
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone as django_timezone
from django.utils.dateparse import parse_date, parse_datetime

# Module imports
from plane.db.models import (
    Issue,
    IssueProperty,
    IssuePropertyOption,
    IssuePropertyValue,
    PropertyDerivationChoices,
    PropertyTypeChoices,
    WorkspaceMember,
)


class PropertyValueError(ValueError):
    """A validation failure whose message is meant for the caller.

    Every message raised as this type is written here, so a view can return it
    verbatim. A plain ValueError escaping from a parser or the ORM is not one
    of these and must not be echoed back.
    """


OPTION_PROPERTY_TYPES = [PropertyTypeChoices.OPTION]

TRUE_VALUES = {"true", "1", "yes"}
FALSE_VALUES = {"false", "0", "no"}


def parse_number(raw):
    """Parse a raw request value into a Decimal or raise ValueError."""
    if isinstance(raw, bool) or raw is None or isinstance(raw, (list, dict)):
        raise PropertyValueError("Value must be numeric")
    try:
        return Decimal(str(raw))
    except InvalidOperation:
        raise PropertyValueError("Value must be numeric")


def parse_boolean(raw):
    """Parse a raw request value into a bool or raise ValueError."""
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        if raw.lower() in TRUE_VALUES:
            return True
        if raw.lower() in FALSE_VALUES:
            return False
    raise PropertyValueError("Value must be a boolean")


def parse_datetime_value(raw):
    """Parse an ISO date or datetime string into an aware datetime or raise ValueError."""
    if not isinstance(raw, str):
        raise PropertyValueError("Value must be an ISO 8601 date or datetime string")
    value = parse_datetime(raw)
    if value is None:
        date_value = parse_date(raw)
        if date_value is None:
            raise PropertyValueError("Value must be an ISO 8601 date or datetime string")
        value = django_timezone.datetime.combine(date_value, django_timezone.datetime.min.time())
    if django_timezone.is_naive(value):
        value = django_timezone.make_aware(value, django_timezone.timezone.utc)
    return value


def options_property(property_obj):
    """The property whose options an OPTION value refers to.

    A property looked up from an option property of an ancestor shows the source's
    options, so filters and queries resolve option names against the source.
    """
    if property_obj.derivation == PropertyDerivationChoices.LOOKUP:
        source = (property_obj.derivation_config or {}).get("source")
        if source and source != "item":
            source_property = IssueProperty.objects.filter(pk=source, project_id=property_obj.project_id).first()
            if source_property is not None:
                return source_property
    return property_obj


def resolve_option(property_obj, raw):
    """Resolve a raw request value to an option of the property.

    Accepts an option id or an option name (names make imports pleasant),
    raises ValueError when the option does not exist on the property.
    """
    if isinstance(raw, (list, dict, bool)) or raw is None:
        raise PropertyValueError("Value must be an option id or option name")
    property_obj = options_property(property_obj)
    raw = str(raw)
    try:
        option_id = uuid.UUID(raw)
        option = IssuePropertyOption.objects.filter(property=property_obj, id=option_id).first()
        if option is not None:
            return option
    except ValueError:
        # raw is not a UUID — fall through to lookup by option name
        pass
    option = IssuePropertyOption.objects.filter(property=property_obj, name=raw).first()
    if option is None:
        raise PropertyValueError(f"Unknown option '{raw}' for property '{property_obj.name}'")
    return option


def number_to_json(number):
    """Return a Decimal as an int when integral, else a float."""
    if number is None:
        return None
    if number == number.to_integral_value():
        return int(number)
    return float(number)


def value_to_json(value):
    """Serialize a single IssuePropertyValue row to `(value, display)` JSON scalars.

    The related ``property``, ``value_option``, ``value_user`` and
    ``value_issue__project`` must be select_related on the row for this to stay
    query-free.
    """
    property_type = value.property.property_type
    if property_type == PropertyTypeChoices.TABLE:
        from plane.utils.property_table import table_display

        rows = value.value_json or []
        return rows, table_display(rows, (value.property.settings or {}).get("columns") or ())
    if property_type in OPTION_PROPERTY_TYPES:
        json_value = str(value.value_option_id) if value.value_option_id else None
        display = value.value_option.name if value.value_option_id else None
    elif property_type == PropertyTypeChoices.DECIMAL:
        json_value = number_to_json(value.value_number)
        display = json_value
    elif property_type == PropertyTypeChoices.DATETIME:
        json_value = value.value_date.isoformat() if value.value_date else None
        display = json_value
    elif property_type == PropertyTypeChoices.BOOLEAN:
        json_value = value.value_boolean
        display = value.value_boolean
    elif property_type == PropertyTypeChoices.RELATION and value.property.is_issue_relation:
        json_value = str(value.value_issue_id) if value.value_issue_id else None
        display = None
        if value.value_issue_id:
            referenced = value.value_issue
            display = f"{referenced.project.identifier}-{referenced.sequence_id} {referenced.name}"
    elif property_type == PropertyTypeChoices.RELATION:
        json_value = str(value.value_user_id) if value.value_user_id else None
        display = value.value_user.display_name if value.value_user_id else None
    else:
        json_value = value.value_text
        display = value.value_text
    return json_value, display


def build_value_maps(queryset):
    """Build `{property_id: value(s)}` and `{property_id: display}` maps for a
    queryset of IssuePropertyValue rows belonging to a single work item."""
    values = {}
    display = {}
    for value in queryset:
        property_id = str(value.property_id)
        json_value, json_display = value_to_json(value)
        if value.property.is_multi_option:
            values.setdefault(property_id, [])
            display.setdefault(property_id, [])
            if value.value_option_id:
                values[property_id].append(json_value)
                display[property_id].append(json_display)
        else:
            values[property_id] = json_value
            display[property_id] = json_display
    return values, display


def build_bulk_value_map(queryset):
    """Build a `{issue_id: {property_id: value(s)}}` map for a queryset of
    IssuePropertyValue rows spanning many work items."""
    result = {}
    for value in queryset:
        issue_values = result.setdefault(str(value.issue_id), {})
        property_id = str(value.property_id)
        json_value, _ = value_to_json(value)
        if value.property.is_multi_option:
            issue_values.setdefault(property_id, [])
            if value.value_option_id:
                issue_values[property_id].append(json_value)
        else:
            issue_values[property_id] = json_value
    return result


def build_value_rows(issue, property_obj, raw):
    """Validate a raw request value against the property type and return
    the IssuePropertyValue rows to insert. Raises ValueError on invalid values."""
    base = {
        "issue": issue,
        "property": property_obj,
        "workspace_id": issue.workspace_id,
        "project_id": issue.project_id,
    }
    if property_obj.is_computed:
        raise PropertyValueError(
            f"'{property_obj.display_name}' is computed from the work item hierarchy and cannot be set"
        )
    # None (or an empty list) clears the property values
    if raw is None or raw == [] or raw == "":
        return []

    property_type = property_obj.property_type
    if property_type == PropertyTypeChoices.TABLE:
        from plane.utils.property_table import parse_table_rows

        rows = parse_table_rows(property_obj, raw)
        return [IssuePropertyValue(**base, value_json=rows)] if rows else []

    if property_obj.is_multi_option:
        raw_values = raw if isinstance(raw, list) else [raw]
        options = []
        for raw_value in raw_values:
            option = resolve_option(property_obj, raw_value)
            if option not in options:
                options.append(option)
        return [IssuePropertyValue(**base, value_option=option) for option in options]

    if isinstance(raw, list):
        raise PropertyValueError("A list of values is only allowed for multi-select properties")

    if property_type == PropertyTypeChoices.OPTION:
        return [IssuePropertyValue(**base, value_option=resolve_option(property_obj, raw))]
    if property_type == PropertyTypeChoices.DECIMAL:
        return [IssuePropertyValue(**base, value_number=parse_number(raw))]
    if property_type == PropertyTypeChoices.DATETIME:
        return [IssuePropertyValue(**base, value_date=parse_datetime_value(raw))]
    if property_type == PropertyTypeChoices.BOOLEAN:
        return [IssuePropertyValue(**base, value_boolean=parse_boolean(raw))]
    if property_type == PropertyTypeChoices.RELATION:
        try:
            user_id = uuid.UUID(str(raw))
        except ValueError:
            raise PropertyValueError("Value must be a user id")
        if not WorkspaceMember.objects.filter(
            workspace_id=issue.workspace_id, member_id=user_id, is_active=True
        ).exists():
            raise PropertyValueError(f"Unknown user '{raw}' in this workspace")
        return [IssuePropertyValue(**base, value_user_id=user_id)]
    # TEXT
    if isinstance(raw, dict):
        raise PropertyValueError("Value must be a string")
    return [IssuePropertyValue(**base, value_text=str(raw))]


def validate_value_payload(issue, slug, project_id, data):
    """Validate a `{property_id: value(s)}` request payload for a work item.

    Returns `(properties, new_rows, error_response_payload)`. When
    `error_response_payload` is not None the payload is invalid and should be
    returned with a 400 status.
    """
    if not isinstance(data, dict) or not data:
        return None, None, {"error": "Expected a non-empty mapping of property id to value"}

    property_ids = []
    for key in data.keys():
        try:
            property_ids.append(str(uuid.UUID(str(key))))
        except ValueError:
            return None, None, {"error": f"Invalid property id '{key}'"}

    properties = {
        str(prop.id): prop
        for prop in IssueProperty.objects.filter(workspace__slug=slug, project_id=project_id, id__in=property_ids)
    }
    unknown = [key for key in data.keys() if str(uuid.UUID(str(key))) not in properties]
    if unknown:
        return None, None, {"error": f"Unknown property id(s): {', '.join(unknown)}"}

    new_rows = []
    errors = {}
    for key, raw in data.items():
        property_obj = properties[str(uuid.UUID(str(key)))]
        try:
            new_rows.extend(build_value_rows(issue, property_obj, raw))
        except PropertyValueError as e:
            errors[str(key)] = str(e)
    if errors:
        return None, None, {"error": "Invalid property values", "errors": errors}

    return properties, new_rows, None


def filter_properties_by_issue_type(queryset, raw_issue_type):
    """Narrow an `IssueProperty` queryset by the `?issue_type=` query param.

    - Absent / falsy: queryset is returned unchanged (existing behavior).
    - A valid UUID: returns properties scoped to that type *plus* unscoped
      (project-wide) properties, i.e. everything applicable to a work item
      of that type.
    - `"null"` / `"none"` (case-insensitive) or `?unscoped=true`: returns
      only unscoped (project-wide) properties.

    Returns `(queryset, error)`; `error` is an error message when
    `raw_issue_type` is present but not a valid UUID or sentinel.
    """
    if not raw_issue_type:
        return queryset, None
    if str(raw_issue_type).strip().lower() in ("null", "none"):
        return queryset.filter(issue_type__isnull=True), None
    try:
        issue_type_id = uuid.UUID(str(raw_issue_type))
    except ValueError:
        return queryset, f"Invalid issue_type id '{raw_issue_type}'"
    return (
        queryset.filter(Q(issue_type_id=issue_type_id) | Q(issue_type__isnull=True)),
        None,
    )


def build_issue_property_filters(query_params, slug, project_id):
    """Translate `property__<property_id>[__gt|__lt]` query params into ORM filters.

    Returns a tuple `(filters, error)` where `filters` is a list of filter
    kwargs dicts (one per query param, each targeting the `property_values`
    relation) and `error` is an error message or None. A `project_id` of None
    resolves the properties workspace-wide, for the workspace level endpoints.
    """
    parsed_params = []
    for key in query_params.keys():
        if not key.startswith("property__"):
            continue
        rest = key[len("property__") :]
        operator = "exact"
        for suffix, op in (("__gt", "gt"), ("__lt", "lt")):
            if rest.endswith(suffix):
                operator = op
                rest = rest[: -len(suffix)]
                break
        try:
            property_id = str(uuid.UUID(rest))
        except ValueError:
            return None, f"Invalid property filter '{key}'"
        parsed_params.append((key, property_id, operator, query_params.get(key)))

    if not parsed_params:
        return [], None

    property_scope = {"workspace__slug": slug}
    if project_id is not None:
        property_scope["project_id"] = project_id
    properties = {
        str(prop.id): prop
        for prop in IssueProperty.objects.filter(
            **property_scope,
            id__in=[param[1] for param in parsed_params],
        )
    }

    filters = []
    for key, property_id, operator, raw in parsed_params:
        property_obj = properties.get(property_id)
        if property_obj is None:
            return None, f"Unknown property id '{property_id}'"

        filter_kwargs = {
            "property_values__property_id": property_id,
            "property_values__deleted_at__isnull": True,
        }
        if property_obj.property_type == PropertyTypeChoices.TABLE:
            return None, f"Table property '{property_obj.display_name}' cannot be filtered by value"
        try:
            if operator in ("gt", "lt"):
                if property_obj.property_type != PropertyTypeChoices.DECIMAL:
                    return None, f"'__{operator}' filters are only supported for DECIMAL properties"
                filter_kwargs[f"property_values__value_number__{operator}"] = parse_number(raw)
            elif property_obj.property_type == PropertyTypeChoices.DECIMAL:
                filter_kwargs["property_values__value_number"] = parse_number(raw)
            elif property_obj.property_type in OPTION_PROPERTY_TYPES:
                filter_kwargs["property_values__value_option_id"] = resolve_option(property_obj, raw).id
            elif property_obj.property_type == PropertyTypeChoices.BOOLEAN:
                filter_kwargs["property_values__value_boolean"] = parse_boolean(raw)
            elif property_obj.property_type == PropertyTypeChoices.DATETIME:
                filter_kwargs["property_values__value_date"] = parse_datetime_value(raw)
            elif property_obj.property_type == PropertyTypeChoices.RELATION:
                filter_kwargs[f"property_values__{relation_column(property_obj)}"] = str(uuid.UUID(str(raw)))
            else:
                filter_kwargs["property_values__value_text"] = raw
        except ValueError:
            return None, (
                f"Invalid value for filter '{key}': expected a value matching the "
                f"property type '{property_obj.property_type}'"
            )
        filters.append(filter_kwargs)
    return filters, None


# --------------------------------------------------------------------------
# Rich filter (complex JSON filter) support: `customproperty_<property_id>`
# --------------------------------------------------------------------------

CUSTOM_PROPERTY_CONDITION_KEY_RE = re.compile(
    r"^customproperty_(?P<property_id>[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})"
    r"(?:__(?P<operator>[a-z_]+))?$"
)

CUSTOM_PROPERTY_SUPPORTED_OPERATORS = {"exact", "in", "gt", "lt", "range", "icontains"}


def parse_custom_property_condition_key(key):
    """Parse a `customproperty_<property_id>[__<operator>]` filter key.

    Returns `(property_id, operator)` or None when the key is not a custom
    property condition key. Raises ValueError for unsupported operators.
    """
    if not isinstance(key, str):
        return None
    match = CUSTOM_PROPERTY_CONDITION_KEY_RE.match(key)
    if match is None:
        return None
    operator = match.group("operator") or "exact"
    if operator not in CUSTOM_PROPERTY_SUPPORTED_OPERATORS:
        raise PropertyValueError(f"Unsupported operator '{operator}' for custom property filters")
    return str(uuid.UUID(match.group("property_id"))), operator


def _parse_condition_scalar(property_obj, raw):
    """Parse a scalar condition value according to the property type.

    Returns a `(lookup_suffix, parsed_value)` tuple targeting the
    `property_values` relation.
    """
    property_type = property_obj.property_type
    if property_type == PropertyTypeChoices.DECIMAL:
        return "value_number", parse_number(raw)
    if property_type in OPTION_PROPERTY_TYPES:
        return "value_option_id", resolve_option(property_obj, raw).id
    if property_type == PropertyTypeChoices.BOOLEAN:
        return "value_boolean", parse_boolean(raw)
    if property_type == PropertyTypeChoices.DATETIME:
        return "value_date", parse_datetime_value(raw)
    if property_type == PropertyTypeChoices.RELATION:
        if property_obj.is_issue_relation:
            return "value_issue_id", _relation_issue_id(property_obj, raw)
        try:
            return "value_user_id", str(uuid.UUID(str(raw)))
        except (ValueError, TypeError):
            raise PropertyValueError("Value must be a user id")
    if isinstance(raw, (list, dict)):
        raise PropertyValueError("Value must be a string")
    return "value_text", str(raw)


def build_custom_property_condition_q(property_obj, operator, raw):
    """Build a Q object for a single custom property filter condition.

    Supported operators: `exact`, `in` (list of values), `gt` / `lt`
    (DECIMAL only) and `range` (DECIMAL or DATETIME, two values).
    Raises ValueError on invalid operator/value combinations.
    """
    if property_obj.property_type == PropertyTypeChoices.TABLE:
        raise PropertyValueError(f"Table property '{property_obj.display_name}' cannot be filtered by value")
    base_kwargs = {
        "property_values__property_id": property_obj.id,
        "property_values__deleted_at__isnull": True,
    }

    if operator == "icontains":
        if property_obj.property_type != PropertyTypeChoices.TEXT:
            raise PropertyValueError("'icontains' filters are only supported for TEXT properties")
        if isinstance(raw, (list, dict, bool)) or raw is None or not str(raw).strip():
            raise PropertyValueError("'icontains' expects some text")
        base_kwargs["property_values__value_text__icontains"] = str(raw)
        return Q(**base_kwargs)

    if operator in ("gt", "lt"):
        if property_obj.property_type == PropertyTypeChoices.DATETIME:
            # "after" / "before" a day: the whole day is excluded
            day = parse_datetime_value(raw)
            if operator == "gt":
                base_kwargs["property_values__value_date__gte"] = day + timedelta(days=1)
            else:
                base_kwargs["property_values__value_date__lt"] = day
            return Q(**base_kwargs)
        if property_obj.property_type != PropertyTypeChoices.DECIMAL:
            raise PropertyValueError(f"'{operator}' filters are only supported for DECIMAL and DATETIME properties")
        base_kwargs[f"property_values__value_number__{operator}"] = parse_number(raw)
        return Q(**base_kwargs)

    if operator == "range":
        values = raw if isinstance(raw, (list, tuple)) else None
        if not values or len(values) != 2:
            raise PropertyValueError("'range' filters expect a list of two values")
        if property_obj.property_type == PropertyTypeChoices.DECIMAL:
            base_kwargs["property_values__value_number__range"] = (
                parse_number(values[0]),
                parse_number(values[1]),
            )
        elif property_obj.property_type == PropertyTypeChoices.DATETIME:
            start = parse_datetime_value(values[0])
            end = parse_datetime_value(values[1])
            # Make a date-only upper bound inclusive of the whole day
            if isinstance(values[1], str) and len(values[1]) <= 10:
                end = end + timedelta(days=1) - timedelta(microseconds=1)
            base_kwargs["property_values__value_date__range"] = (start, end)
        else:
            raise PropertyValueError("'range' filters are only supported for DECIMAL and DATETIME properties")
        return Q(**base_kwargs)

    if operator == "in":
        values = raw if isinstance(raw, (list, tuple)) else [raw]
        if not values:
            raise PropertyValueError("'in' filters expect a non-empty list of values")
        lookup = None
        parsed_values = []
        for value in values:
            lookup, parsed = _parse_condition_scalar(property_obj, value)
            parsed_values.append(parsed)
        base_kwargs[f"property_values__{lookup}__in"] = parsed_values
        return Q(**base_kwargs)

    # exact
    if property_obj.property_type == PropertyTypeChoices.DATETIME and isinstance(raw, str) and len(raw) <= 10:
        # Date-only equality matches the whole day
        start = parse_datetime_value(raw)
        end = start + timedelta(days=1) - timedelta(microseconds=1)
        base_kwargs["property_values__value_date__range"] = (start, end)
        return Q(**base_kwargs)
    lookup, parsed = _parse_condition_scalar(property_obj, raw)
    base_kwargs[f"property_values__{lookup}"] = parsed
    return Q(**base_kwargs)


# --------------------------------------------------------------------------
# Query language support: one `Q` per custom property comparison
# --------------------------------------------------------------------------

# The lookups each property type answers. Keys are the lookup names of
# `plane.utils.pql.fields`.
CUSTOM_PROPERTY_LOOKUPS_BY_TYPE = {
    PropertyTypeChoices.TEXT: frozenset({"exact", "in", "icontains", "isnull"}),
    PropertyTypeChoices.DECIMAL: frozenset({"exact", "in", "gt", "gte", "lt", "lte", "range", "isnull"}),
    PropertyTypeChoices.OPTION: frozenset({"exact", "in", "isnull"}),
    PropertyTypeChoices.DATETIME: frozenset({"exact", "gt", "gte", "lt", "lte", "range", "isnull"}),
    PropertyTypeChoices.BOOLEAN: frozenset({"exact", "isnull"}),
    PropertyTypeChoices.RELATION: frozenset({"exact", "in", "isnull"}),
    PropertyTypeChoices.TABLE: frozenset({"isnull"}),
}


def _is_date_only(raw):
    return isinstance(raw, str) and len(raw.strip()) <= 10


def _parse_lookup_datetime(raw):
    """Parse a comparison value into an aware datetime; datetimes pass through."""
    if isinstance(raw, django_timezone.datetime):
        return raw if not django_timezone.is_naive(raw) else django_timezone.make_aware(raw)
    return parse_datetime_value(raw)


def relation_column(property_obj):
    """The value column a RELATION property stores its reference in."""
    return "value_issue_id" if property_obj.is_issue_relation else "value_user_id"


def _relation_issue_id(property_obj, raw):
    """Resolve a work item reference: an id, an identifier like `PROJ-12`, or an exact name."""
    if isinstance(raw, (list, dict, bool)) or raw is None:
        raise PropertyValueError("Value must be a work item id, identifier (PROJ-12) or name")
    raw = str(raw).strip()
    try:
        return str(uuid.UUID(raw))
    except ValueError:
        pass
    issues = Issue.issue_objects.filter(workspace_id=property_obj.workspace_id)
    identifier = re.match(r"^([A-Za-z0-9_]+)-(\d+)$", raw)
    if identifier:
        match = issues.filter(
            project__identifier__iexact=identifier.group(1), sequence_id=int(identifier.group(2))
        ).values_list("id", flat=True)
    else:
        match = issues.filter(project_id=property_obj.project_id, name__iexact=raw).values_list("id", flat=True)
    found = list(match[:2])
    if not found:
        raise PropertyValueError(f"Unknown work item '{raw}'")
    return str(found[0])


def relation_value(property_obj, raw):
    """`(column, id)` for a RELATION comparison value: a user or a work item."""
    if property_obj.is_issue_relation:
        return "value_issue_id", _relation_issue_id(property_obj, raw)
    return "value_user_id", _relation_user_id(property_obj, raw)


def _relation_user_id(property_obj, raw):
    """Resolve a RELATION value: a user id, or a display name or email in the workspace."""
    if isinstance(raw, (list, dict, bool)) or raw is None:
        raise PropertyValueError("Value must be a user id, display name or email")
    raw = str(raw).strip()
    try:
        return str(uuid.UUID(raw))
    except ValueError:
        pass
    members = list(
        WorkspaceMember.objects.filter(workspace_id=property_obj.workspace_id, is_active=True)
        .filter(Q(member__display_name__iexact=raw) | Q(member__email__iexact=raw))
        .values_list("member_id", flat=True)[:2]
    )
    if not members:
        raise PropertyValueError(f"Unknown user '{raw}' in this workspace")
    return str(members[0])


def build_custom_property_lookup_q(property_obj, lookup, raw):
    """Build the `Q` for `cf[<property>] <lookup> <raw>` on a work item queryset.

    Each comparison becomes an `EXISTS` over the property's value rows, so it
    composes correctly under `OR` and `NOT` and never multiplies rows through
    a join. `isnull` is true for a work item with no value row at all.
    Raises `PropertyValueError` for a lookup the property type does not
    support or a value that does not parse.
    """
    property_type = property_obj.property_type
    if lookup not in CUSTOM_PROPERTY_LOOKUPS_BY_TYPE.get(property_type, frozenset()):
        raise PropertyValueError(
            f"'{lookup}' is not supported on '{property_obj.display_name}' ({property_type.lower()} property)"
        )

    rows = IssuePropertyValue.objects.filter(
        issue_id=OuterRef("id"), property_id=property_obj.id, deleted_at__isnull=True
    )

    if lookup == "isnull":
        if not isinstance(raw, bool):
            raise PropertyValueError("'is null' expects true or false")
        has_value = Q(Exists(rows))
        return ~has_value if raw else has_value

    if lookup == "in":
        values = list(raw) if isinstance(raw, (list, tuple)) else [raw]
        if not values:
            raise PropertyValueError("'in' expects a non-empty list of values")
        column = None
        parsed = []
        for value in values:
            column, value = _lookup_scalar(property_obj, value)
            parsed.append(value)
        return Q(Exists(rows.filter(**{f"{column}__in": parsed})))

    if lookup == "icontains":
        if isinstance(raw, (list, dict, bool)) or raw is None:
            raise PropertyValueError("'~' expects a string")
        return Q(Exists(rows.filter(value_text__icontains=str(raw))))

    if lookup == "range":
        values = raw if isinstance(raw, (list, tuple)) else None
        if not values or len(values) != 2:
            raise PropertyValueError("'range' expects a list of two values")
        if property_type == PropertyTypeChoices.DECIMAL:
            return Q(Exists(rows.filter(value_number__range=(parse_number(values[0]), parse_number(values[1])))))
        start = _parse_lookup_datetime(values[0])
        end = _parse_lookup_datetime(values[1])
        if _is_date_only(values[1]):
            end = end + timedelta(days=1) - timedelta(microseconds=1)
        return Q(Exists(rows.filter(value_date__range=(start, end))))

    if lookup in ("gt", "gte", "lt", "lte"):
        if property_type == PropertyTypeChoices.DECIMAL:
            return Q(Exists(rows.filter(**{f"value_number__{lookup}": parse_number(raw)})))
        value = _parse_lookup_datetime(raw)
        # A bare date means the whole day: "after 2026-01-01" starts on the
        # 2nd and "up to 2026-12-31" includes the 31st.
        if _is_date_only(raw) and lookup == "gt":
            return Q(Exists(rows.filter(value_date__gte=value + timedelta(days=1))))
        if _is_date_only(raw) and lookup == "lte":
            return Q(Exists(rows.filter(value_date__lt=value + timedelta(days=1))))
        return Q(Exists(rows.filter(**{f"value_date__{lookup}": value})))

    # exact
    if property_type == PropertyTypeChoices.DATETIME:
        start = _parse_lookup_datetime(raw)
        if _is_date_only(raw):
            end = start + timedelta(days=1) - timedelta(microseconds=1)
            return Q(Exists(rows.filter(value_date__range=(start, end))))
        return Q(Exists(rows.filter(value_date=start)))
    column, value = _lookup_scalar(property_obj, raw)
    return Q(Exists(rows.filter(**{column: value})))


def _lookup_scalar(property_obj, raw):
    """Parse one comparison value into `(value column, parsed value)`."""
    property_type = property_obj.property_type
    if property_type == PropertyTypeChoices.DECIMAL:
        return "value_number", parse_number(raw)
    if property_type == PropertyTypeChoices.OPTION:
        return "value_option_id", resolve_option(property_obj, raw).id
    if property_type == PropertyTypeChoices.BOOLEAN:
        return "value_boolean", parse_boolean(raw)
    if property_type == PropertyTypeChoices.RELATION:
        return relation_value(property_obj, raw)
    if isinstance(raw, (list, dict, bool)) or raw is None:
        raise PropertyValueError("Value must be a string")
    return "value_text", str(raw)
