# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""TABLE work item properties: rows of typed columns, such as the line items of an invoice."""

import pytest
from rest_framework import status

from plane.db.models import (
    Issue,
    IssueProperty,
    IssuePropertyValue,
    Project,
    ProjectMember,
    PropertyTypeChoices,
    State,
)
from plane.utils.issue_type import link_starter_type

LINE_ITEM_COLUMNS = [
    {"key": "item_id", "name": "Item ID", "type": "TEXT"},
    {"key": "description", "name": "Description", "type": "TEXT", "required": True},
    {"key": "unit", "name": "Unit", "type": "OPTION", "options": ["pcs", "h", "licences"]},
    {"key": "quantity", "name": "Quantity", "type": "DECIMAL", "required": True},
    {"key": "unit_price", "name": "Unit price", "type": "DECIMAL", "required": True},
    {"key": "total", "name": "Total", "type": "DECIMAL", "formula": {"multiply": ["quantity", "unit_price"]}},
]


@pytest.fixture
def project(db, workspace, create_user):
    project = Project.objects.create(name="Funnel", identifier="FUN", workspace=workspace, created_by=create_user)
    ProjectMember.objects.create(project=project, member=create_user, role=20, is_active=True)
    return project


@pytest.fixture
def issue(db, project, create_user):
    state = State.objects.create(
        name="Backlog", group="backlog", color="#000000", project=project, workspace=project.workspace
    )
    return Issue.objects.create(
        name="Invoice",
        project=project,
        workspace=project.workspace,
        state=state,
        created_by=create_user,
        type=link_starter_type(project),
    )


@pytest.fixture
def line_items(db, project, create_user):
    return IssueProperty.objects.create(
        name="Line items",
        display_name="Line items",
        property_type=PropertyTypeChoices.TABLE,
        settings={"columns": LINE_ITEM_COLUMNS},
        project=project,
        workspace=project.workspace,
        created_by=create_user,
    )


def property_url(workspace_slug, project_id, property_id=None):
    url = f"/api/v1/workspaces/{workspace_slug}/projects/{project_id}/work-item-properties/"
    return f"{url}{property_id}/" if property_id else url


def values_url(workspace_slug, project_id, work_item_id):
    return f"/api/v1/workspaces/{workspace_slug}/projects/{project_id}/work-items/{work_item_id}/property-values/"


@pytest.mark.contract
class TestTablePropertyDefinition:
    @pytest.mark.django_db
    def test_create_table_property(self, api_key_client, workspace, project):
        response = api_key_client.post(
            property_url(workspace.slug, project.id),
            {"name": "Line items", "property_type": "TABLE", "settings": {"columns": LINE_ITEM_COLUMNS}},
            format="json",
        )

        assert response.status_code == status.HTTP_201_CREATED, response.data
        columns = response.data["settings"]["columns"]
        assert [column["key"] for column in columns] == [column["key"] for column in LINE_ITEM_COLUMNS]
        assert columns[0]["required"] is False
        assert columns[5]["formula"] == {"multiply": ["quantity", "unit_price"]}

    @pytest.mark.django_db
    def test_table_needs_columns(self, api_key_client, workspace, project):
        response = api_key_client.post(
            property_url(workspace.slug, project.id),
            {"name": "Line items", "property_type": "TABLE"},
            format="json",
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "settings" in response.data

    @pytest.mark.django_db
    @pytest.mark.parametrize(
        "columns",
        [
            [{"key": "Bad Key", "name": "Bad", "type": "TEXT"}],
            [{"key": "a", "name": "A", "type": "TEXT"}, {"key": "a", "name": "A again", "type": "TEXT"}],
            [{"key": "a", "name": "A", "type": "FILE"}],
            [{"key": "unit", "name": "Unit", "type": "OPTION"}],
            [{"key": "a", "name": "A", "type": "TEXT", "formula": {"multiply": ["a", "a"]}}],
            [
                {"key": "quantity", "name": "Quantity", "type": "DECIMAL"},
                {"key": "total", "name": "Total", "type": "DECIMAL", "formula": {"multiply": ["quantity", "price"]}},
            ],
        ],
    )
    def test_bad_columns_are_refused(self, api_key_client, workspace, project, columns):
        response = api_key_client.post(
            property_url(workspace.slug, project.id),
            {"name": "Line items", "property_type": "TABLE", "settings": {"columns": columns}},
            format="json",
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert IssueProperty.objects.count() == 0

    @pytest.mark.django_db
    def test_table_cannot_be_derived(self, api_key_client, workspace, project):
        response = api_key_client.post(
            property_url(workspace.slug, project.id),
            {
                "name": "Line items",
                "property_type": "TABLE",
                "settings": {"columns": LINE_ITEM_COLUMNS},
                "derivation": "INHERIT",
            },
            format="json",
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.contract
class TestTablePropertyValues:
    @pytest.mark.django_db
    def test_put_and_get_rows(self, api_key_client, workspace, project, issue, line_items):
        url = values_url(workspace.slug, project.id, issue.id)
        rows = [
            {
                "item_id": "OLU-ASW",
                "description": "Licences 2026",
                "unit": "licences",
                "quantity": 450,
                "unit_price": "68.90",
            },
            {"description": "Licences 2026, second batch", "quantity": "450", "unit_price": 63.6, "total": "1"},
        ]

        response = api_key_client.put(url, {str(line_items.id): rows}, format="json")

        assert response.status_code == status.HTTP_200_OK, response.data
        expected = [
            {
                "item_id": "OLU-ASW",
                "description": "Licences 2026",
                "unit": "licences",
                "quantity": "450",
                "unit_price": "68.90",
                "total": "31005.00",
            },
            {"description": "Licences 2026, second batch", "quantity": "450", "unit_price": "63.6", "total": "28620.0"},
        ]
        assert response.data["values"][str(line_items.id)] == expected

        response = api_key_client.get(url)
        assert response.data["values"][str(line_items.id)] == expected
        assert response.data["display"][str(line_items.id)] == (
            "2 rows: OLU-ASW | Licences 2026 | licences | 450 | 68.90 | 31005.00; "
            "Licences 2026, second batch | 450 | 63.6 | 28620.0"
        )
        value = IssuePropertyValue.objects.get(issue=issue, property=line_items)
        assert value.value_json == expected

    @pytest.mark.django_db
    def test_empty_list_clears_the_rows(self, api_key_client, workspace, project, issue, line_items):
        url = values_url(workspace.slug, project.id, issue.id)
        api_key_client.put(
            url, {str(line_items.id): [{"description": "One", "quantity": 1, "unit_price": 1}]}, format="json"
        )

        response = api_key_client.put(url, {str(line_items.id): []}, format="json")

        assert response.status_code == status.HTTP_200_OK
        assert not IssuePropertyValue.objects.filter(issue=issue, property=line_items).exists()

    @pytest.mark.django_db
    @pytest.mark.parametrize(
        "rows, message",
        [
            ({"description": "not a list"}, "list of rows"),
            ([{"quantity": 1, "unit_price": 1}], "Row 1, column 'Description': a value is required"),
            ([{"description": "x", "quantity": "many", "unit_price": 1}], "Row 1, column 'Quantity' must be a number"),
            (
                [{"description": "x", "quantity": 1, "unit_price": 1, "unit": "kg"}],
                "Row 1, column 'Unit' must be one of",
            ),
            ([{"description": "x", "quantity": 1, "unit_price": 1, "colour": "red"}], "unknown columns: colour"),
        ],
    )
    def test_bad_rows_are_refused(self, api_key_client, workspace, project, issue, line_items, rows, message):
        response = api_key_client.put(
            values_url(workspace.slug, project.id, issue.id), {str(line_items.id): rows}, format="json"
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert message in response.data["errors"][str(line_items.id)]
        assert not IssuePropertyValue.objects.filter(issue=issue, property=line_items).exists()
