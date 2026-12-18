"""TABLE properties: rows of typed columns, which this fork adds and plane-sdk does not know."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from plane.models.work_item_properties import WorkItemProperty, WorkItemPropertyValueDetail

from plane_mcp.tools import workitem_property

COLUMNS = [
    {"key": "description", "name": "Description", "type": "TEXT", "required": True},
    {"key": "quantity", "name": "Quantity", "type": "DECIMAL"},
    {"key": "unit_price", "name": "Unit price", "type": "DECIMAL"},
    {"key": "total", "name": "Total", "type": "DECIMAL", "formula": {"multiply": ["quantity", "unit_price"]}},
]


@pytest.fixture
def http(monkeypatch):
    """Record the v1 requests the tool sends and answer each with `answer`."""
    sent = []
    answer = {"status": 200, "body": {}}

    def fake_request(method, url, headers, json, timeout):
        sent.append({"method": method, "url": url, "json": json})
        body = answer["body"]
        return SimpleNamespace(
            status_code=answer["status"],
            text=body if isinstance(body, str) else "",
            content=b"x",
            json=lambda: body,
        )

    monkeypatch.setattr(workitem_property, "v1_request", lambda client, path: (f"https://plane/api/v1/{path}", {}))
    monkeypatch.setattr(workitem_property.requests, "request", fake_request)
    return SimpleNamespace(sent=sent, answer=answer)


def _call(registered, **kwargs):
    return registered["workitem_property"].fn(**kwargs)


def test_a_table_property_is_read_with_its_columns():
    """plane-sdk's enum has no TABLE; listing a project with one must not fail."""
    prop = WorkItemProperty.model_validate(
        {"display_name": "Line items", "property_type": "TABLE", "settings": {"columns": COLUMNS}}
    )
    assert prop.property_type == "TABLE"
    assert prop.settings["columns"][3]["formula"] == {"multiply": ["quantity", "unit_price"]}


def test_a_table_value_is_read_as_rows():
    detail = WorkItemPropertyValueDetail.model_validate(
        {
            "id": "v-1",
            "issue_id": "wi-1",
            "property_id": "p-1",
            "value": [{"description": "Licences", "quantity": "450"}],
        }
    )
    assert detail.value == [{"description": "Licences", "quantity": "450"}]


def test_create_table_posts_the_columns(registered, spy, http):
    http.answer["body"] = {"id": "p-1", "display_name": "Line items", "property_type": "TABLE"}

    result = _call(
        registered,
        action="create",
        project_id="proj-1",
        workitem_type_id="type-1",
        display_name="Line items",
        property_type="TABLE",
        columns=json.dumps(COLUMNS),
    )

    assert isinstance(result, WorkItemProperty) and result.property_type == "TABLE"
    [request] = http.sent
    assert request["method"] == "POST"
    assert request["url"].endswith("workspaces/acme/projects/proj-1/work-item-properties/")
    assert request["json"]["settings"] == {"columns": COLUMNS}
    assert request["json"]["issue_type"] == "type-1"
    assert not spy.recorder.calls


@pytest.mark.parametrize(
    ("columns", "message"),
    [("", "columns"), ("[{]", "not valid JSON"), ('{"key": "a"}', "JSON array of objects")],
)
def test_create_table_needs_well_formed_columns(registered, spy, http, columns, message):
    result = _call(
        registered,
        action="create",
        project_id="proj-1",
        display_name="Line items",
        property_type="TABLE",
        columns=columns,
    )

    assert isinstance(result, str) and result.startswith("Error:") and message in result
    assert not http.sent


def test_columns_are_refused_for_other_types(registered, spy, http):
    result = _call(
        registered,
        action="create",
        project_id="proj-1",
        display_name="Amount",
        property_type="DECIMAL",
        columns=json.dumps(COLUMNS),
    )

    assert isinstance(result, str) and result.startswith("Error:")
    assert not http.sent and not spy.recorder.calls


def test_set_rows_puts_them_and_returns_what_the_server_stored(registered, spy, http):
    stored = [{"description": "Licences", "quantity": "450", "unit_price": "68.90", "total": "31005.00"}]
    http.answer["body"] = {"values": {"p-1": stored}}

    result = _call(
        registered,
        action="set_value",
        project_id="proj-1",
        workitem_id="wi-1",
        property_id="p-1",
        rows=json.dumps([{"description": "Licences", "quantity": "450", "unit_price": "68.90"}]),
    )

    assert result == {"property_id": "p-1", "rows": stored}
    [request] = http.sent
    assert request["method"] == "PUT"
    assert request["url"].endswith("workspaces/acme/projects/proj-1/work-items/wi-1/property-values/")
    assert request["json"] == {"p-1": [{"description": "Licences", "quantity": "450", "unit_price": "68.90"}]}


def test_a_refused_row_comes_back_as_an_error(registered, spy, http):
    http.answer.update(status=400, body='{"errors": {"p-1": "Row 1, column \'Quantity\' must be a number"}}')

    result = _call(
        registered,
        action="set_value",
        project_id="proj-1",
        workitem_id="wi-1",
        property_id="p-1",
        rows=json.dumps([{"description": "x", "quantity": "many"}]),
    )

    assert isinstance(result, str) and result.startswith("Error:") and "must be a number" in result


def test_rows_and_value_are_not_mixed(registered, spy, http):
    result = _call(
        registered,
        action="set_value",
        project_id="proj-1",
        workitem_id="wi-1",
        property_id="p-1",
        value="x",
        rows="[]",
    )

    assert isinstance(result, str) and result.startswith("Error:")
    assert not http.sent


def test_create_sends_the_name_the_api_requires(registered, spy):
    """The API keys a property by `name`; the SDK model dropped it, so every create was refused."""
    _call(registered, action="create", project_id="proj-1", display_name="Quantity", property_type="DECIMAL")

    data = spy.recorder.only().kwargs["data"]
    assert data.model_dump(exclude_none=True)["name"] == "Quantity"
