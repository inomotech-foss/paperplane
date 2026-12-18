# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""TABLE work item properties: rows of typed columns, such as the line items of an invoice.

A TABLE property defines its columns in ``settings["columns"]``::

    {"columns": [
        {"key": "item_id", "name": "Item ID", "type": "TEXT"},
        {"key": "description", "name": "Description", "type": "TEXT", "required": true},
        {"key": "unit", "name": "Unit", "type": "OPTION", "options": ["pcs", "h", "days"]},
        {"key": "quantity", "name": "Quantity", "type": "DECIMAL", "required": true},
        {"key": "unit_price", "name": "Unit price", "type": "DECIMAL", "required": true},
        {"key": "total", "name": "Total", "type": "DECIMAL", "formula": {"multiply": ["quantity", "unit_price"]}}
    ]}

A work item holds its rows in one value row (``IssuePropertyValue.value_json``), a list of
``{column key: value}`` objects. Decimals are kept as strings so amounts stay exact, dates as
ISO strings, options by name. A formula column is computed on every write; a value sent for it
is ignored.
"""

# Python imports
import re
from decimal import Decimal, InvalidOperation

# Third party imports
from rest_framework import serializers

# Module imports
from plane.utils.issue_property import PropertyValueError, parse_boolean, parse_datetime_value

COLUMN_TYPES = ("TEXT", "DECIMAL", "DATETIME", "BOOLEAN", "OPTION")
COLUMN_KEY = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
MAX_COLUMNS = 30
MAX_OPTIONS = 200
MAX_ROWS = 500
MAX_TEXT = 10000
MAX_NAME = 255


class TableSettingsError(serializers.ValidationError):
    """Column definitions the API rejects. Its message is written for the caller and is
    reported on `settings`, so a serializer can let it propagate as it is."""

    def __init__(self, message):
        super().__init__({"settings": message})


def _text(raw, what, limit):
    if not isinstance(raw, str) or not raw.strip():
        raise TableSettingsError(f"{what} must be a non-empty string")
    value = raw.strip()
    if len(value) > limit:
        raise TableSettingsError(f"{what} has at most {limit} characters")
    return value


def validate_table_settings(settings):
    """Check the column definitions of a TABLE property; return the normalized settings.

    Raises TableSettingsError with a message meant for the caller.
    """
    if not isinstance(settings, dict):
        raise TableSettingsError("settings must be an object")
    columns = settings.get("columns")
    if not isinstance(columns, list) or not columns:
        raise TableSettingsError("A table needs settings.columns, a list of at least one column")
    if len(columns) > MAX_COLUMNS:
        raise TableSettingsError(f"A table has at most {MAX_COLUMNS} columns")

    normalized = []
    keys = set()
    for index, column in enumerate(columns, start=1):
        if not isinstance(column, dict):
            raise TableSettingsError(f"Column {index} must be an object")
        unknown = set(column) - {"key", "name", "type", "options", "required", "formula"}
        if unknown:
            raise TableSettingsError(f"Column {index} has unknown fields: {', '.join(sorted(unknown))}")
        key = column.get("key")
        if not isinstance(key, str) or not COLUMN_KEY.match(key):
            raise TableSettingsError(
                f"Column {index} needs a key of lowercase letters, digits and underscores, starting with a letter"
            )
        if key in keys:
            raise TableSettingsError(f"Column key '{key}' is used twice")
        keys.add(key)
        name = _text(column.get("name"), f"The name of column '{key}'", MAX_NAME)
        column_type = column.get("type")
        if column_type not in COLUMN_TYPES:
            raise TableSettingsError(f"The type of column '{key}' must be one of {', '.join(COLUMN_TYPES)}")
        required = column.get("required", False)
        if not isinstance(required, bool):
            raise TableSettingsError(f"required of column '{key}' must be true or false")
        entry = {"key": key, "name": name, "type": column_type, "required": required}

        if column_type == "OPTION":
            options = column.get("options")
            if not isinstance(options, list) or not options:
                raise TableSettingsError(f"Option column '{key}' needs a list of options")
            if len(options) > MAX_OPTIONS:
                raise TableSettingsError(f"Option column '{key}' has at most {MAX_OPTIONS} options")
            names = [_text(option, f"An option of column '{key}'", MAX_NAME) for option in options]
            if len(set(names)) != len(names):
                raise TableSettingsError(f"Option column '{key}' lists an option twice")
            entry["options"] = names
        elif "options" in column:
            raise TableSettingsError(f"Only an OPTION column has options, not '{key}'")

        if "formula" in column:
            entry["formula"] = column["formula"]
        normalized.append(entry)

    by_key = {column["key"]: column for column in normalized}
    for column in normalized:
        formula = column.get("formula")
        if formula is None:
            continue
        if column["type"] != "DECIMAL":
            raise TableSettingsError(f"Only a DECIMAL column can have a formula, not '{column['key']}'")
        if column["required"]:
            raise TableSettingsError(f"Column '{column['key']}' is computed and cannot be required")
        factors = formula.get("multiply") if isinstance(formula, dict) and set(formula) == {"multiply"} else None
        if not isinstance(factors, list) or len(factors) < 2:
            raise TableSettingsError(
                f"The formula of column '{column['key']}' must be {{\"multiply\": [column key, column key, ...]}}"
            )
        for factor in factors:
            source = by_key.get(factor) if isinstance(factor, str) else None
            if source is None or source["type"] != "DECIMAL" or "formula" in source:
                raise TableSettingsError(
                    f"The formula of column '{column['key']}' multiplies DECIMAL columns people fill in; "
                    f"'{factor}' is not one"
                )
        column["formula"] = {"multiply": list(factors)}

    return {**settings, "columns": normalized}


def _decimal(raw):
    if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
        raise PropertyValueError("must be a number")
    try:
        number = Decimal(str(raw).strip())
    except InvalidOperation:
        raise PropertyValueError("must be a number")
    if not number.is_finite():
        raise PropertyValueError("must be a number")
    return number


def decimal_to_json(number):
    """A Decimal as a plain string without exponent, such as "68.90" or "450"."""
    return format(number, "f")


def _cell(column, raw):
    column_type = column["type"]
    if column_type == "TEXT":
        if not isinstance(raw, (str, int, float)) or isinstance(raw, bool):
            raise PropertyValueError("must be text")
        text = str(raw)
        if len(text) > MAX_TEXT:
            raise PropertyValueError(f"has at most {MAX_TEXT} characters")
        return text
    if column_type == "DECIMAL":
        return decimal_to_json(_decimal(raw))
    if column_type == "BOOLEAN":
        return parse_boolean(raw)
    if column_type == "DATETIME":
        value = parse_datetime_value(raw)
        if isinstance(raw, str) and len(raw.strip()) <= 10:
            return value.date().isoformat()
        return value.isoformat()
    # OPTION
    options = column.get("options") or []
    if not isinstance(raw, str) or raw not in options:
        raise PropertyValueError(f"must be one of {', '.join(options)}")
    return raw


def _is_empty(raw):
    return raw is None or (isinstance(raw, str) and not raw.strip())


def parse_table_rows(property_obj, raw):
    """Validate the rows of a TABLE property; return them normalized for `value_json`.

    Raises PropertyValueError naming the row and column of the first problem.
    """
    columns = (property_obj.settings or {}).get("columns") or []
    if not columns:
        raise PropertyValueError(f"'{property_obj.display_name}' has no columns")
    if not isinstance(raw, list):
        raise PropertyValueError("A table value must be a list of rows")
    if len(raw) > MAX_ROWS:
        raise PropertyValueError(f"A table has at most {MAX_ROWS} rows")
    keys = {column["key"] for column in columns}

    rows = []
    for number, row in enumerate(raw, start=1):
        if not isinstance(row, dict):
            raise PropertyValueError(f"Row {number} must be an object of column key to value")
        unknown = set(row) - keys
        if unknown:
            raise PropertyValueError(f"Row {number} has unknown columns: {', '.join(sorted(unknown))}")
        normalized = {}
        for column in columns:
            if "formula" in column:
                continue
            value = row.get(column["key"])
            if _is_empty(value):
                if column.get("required"):
                    raise PropertyValueError(f"Row {number}, column '{column['name']}': a value is required")
                continue
            try:
                normalized[column["key"]] = _cell(column, value)
            except PropertyValueError as error:
                raise PropertyValueError(f"Row {number}, column '{column['name']}' {error}")
        for column in columns:
            formula = column.get("formula")
            if formula is None:
                continue
            factors = [normalized.get(key) for key in formula["multiply"]]
            if any(factor is None for factor in factors):
                continue
            product = Decimal(1)
            for factor in factors:
                product *= Decimal(factor)
            normalized[column["key"]] = decimal_to_json(product)
        rows.append(normalized)
    return rows


MAX_DISPLAY = 500


def table_display(rows, columns=()):
    """The rows as one short text, for activities and plain lists.

    Each row shows its values in the order of the columns (the database keeps the keys of a
    row in its own order), so a changed cell changes the text.
    """
    rows = rows or []
    if not rows:
        return None
    keys = [column["key"] for column in columns if isinstance(column, dict) and "key" in column]

    def cells(row):
        ordered = [row[key] for key in keys if key in row]
        ordered += [value for key, value in row.items() if key not in keys]
        return " | ".join(str(value) for value in ordered)

    text = "; ".join(cells(row) for row in rows)
    if len(text) > MAX_DISPLAY:
        text = text[: MAX_DISPLAY - 1] + "\u2026"
    count = len(rows)
    return f"{count} row{'' if count == 1 else 's'}: {text}"
