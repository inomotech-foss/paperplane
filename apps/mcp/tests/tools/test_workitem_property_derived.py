"""Derived properties (FORMULA, ROLLUP, LOOKUP) and listing a project that holds a TABLE property."""

from __future__ import annotations

import json

import pytest
from plane.models.work_item_properties import WorkItemProperty


def _call(registered, **kwargs):
    return registered["workitem_property"].fn(**kwargs)


def test_a_table_property_serializes():
    """plane-sdk's serializer called `.value` on the type, so listing a project with a table failed."""
    prop = WorkItemProperty.model_validate({"display_name": "Line items", "property_type": "TABLE"})

    assert json.loads(prop.model_dump_json())["property_type"] == "TABLE"


def test_a_known_type_still_serializes_as_its_name():
    prop = WorkItemProperty.model_validate({"display_name": "Quantity", "property_type": "DECIMAL"})

    assert prop.model_dump()["property_type"] == "DECIMAL"


def test_the_derivation_is_read_back():
    prop = WorkItemProperty.model_validate(
        {"display_name": "Total", "property_type": "DECIMAL", "derivation": "FORMULA"}
    )

    assert prop.model_dump()["derivation"] == "FORMULA"


def test_create_sends_a_formula(registered, spy):
    _call(
        registered,
        action="create",
        project_id="proj-1",
        workitem_type_id="type-1",
        display_name="Total",
        property_type="DECIMAL",
        derivation="FORMULA",
        derivation_config='{"multiply": ["q", "p"]}',
    )

    sent = spy.recorder.only().kwargs["data"].model_dump(exclude_none=True)
    assert sent["derivation"] == "FORMULA"
    assert sent["derivation_config"] == {"multiply": ["q", "p"]}
    # The type-scoped create needs the name too.
    assert sent["name"] == "Total"


def test_update_sends_a_rollup(registered, spy):
    config = {"source": "total", "function": "sum", "scope": "children", "issue_type": "line"}
    _call(
        registered,
        action="update",
        project_id="proj-1",
        workitem_property_id="net",
        derivation="ROLLUP",
        derivation_config=json.dumps(config),
    )

    sent = spy.recorder.only().kwargs["data"].model_dump(exclude_none=True)
    assert sent == {"derivation": "ROLLUP", "derivation_config": config}


def test_none_turns_a_property_back_into_an_ordinary_one(registered, spy):
    _call(registered, action="update", project_id="proj-1", workitem_property_id="net", derivation="NONE")

    sent = spy.recorder.only().kwargs["data"].model_dump(exclude_none=True)
    assert sent == {"derivation": "NONE", "derivation_config": {}}


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"derivation": "FORMULA"}, "needs derivation_config"),
        ({"derivation": "FORMULA", "derivation_config": "[1]"}, "JSON object"),
        ({"derivation": "FORMULA", "derivation_config": "{"}, "not valid JSON"),
        ({"derivation_config": "{}"}, "needs a derivation"),
        ({"derivation": "SUM"}, "derivation"),
    ],
)
def test_a_bad_derivation_is_refused_before_any_call(registered, spy, kwargs, message):
    result = _call(
        registered, action="create", project_id="proj-1", display_name="Total", property_type="DECIMAL", **kwargs
    )

    assert isinstance(result, str) and result.startswith("Error") and message in result
    assert not spy.recorder.calls


def test_a_derived_property_needs_a_project(registered, spy):
    result = _call(
        registered,
        action="create",
        display_name="Total",
        property_type="DECIMAL",
        derivation="FORMULA",
        derivation_config='{"multiply": ["q", "p"]}',
    )

    assert "project_id" in result
    assert not spy.recorder.calls
