# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from collections import defaultdict

# Django imports
from django.contrib.postgres.aggregates import ArrayAgg
from django.contrib.postgres.fields import ArrayField
from django.db.models import Count, Exists, OuterRef, Q, Subquery, UUIDField, Value
from django.db.models.functions import Coalesce, Lower

# Third party imports
from rest_framework import status
from rest_framework.response import Response
from drf_spectacular.utils import extend_schema

# Module imports
from plane.app.serializers.response.page import PageQueryResponse
from plane.app.serializers.request.page import PAGE_QUERY_PARAMETERS
from plane.app.permissions import ROLE, WorkspaceEntityPermission
from plane.app.serializers import PageQuerySerializer
from plane.db.models import Label, Page, PageIndexEntry, PageLabel, ProjectPage
from plane.utils import page_metadata, page_quiz

# Local imports
from ..base import BaseAPIView

DEFAULT_LIMIT = 20
MAX_LIMIT = 100
# Matches MAX_CHILD_PAGES_DEPTH in the editor's child-pages extension.
MAX_TREE_DEPTH = 20

# Query block columns that read the page metadata, by the labels authors give them
METADATA_COLUMNS = {
    "owner": ("owner", "document owner", "eigentümer", "verantwortlich"),
    "classification": ("classification", "klassifizierung", "klassifikation"),
}

SORT_FIELDS = {"title": "name", "modified": "-updated_at", "created": "-created_at"}


def _limit(request):
    try:
        limit = int(request.GET.get("limit") or DEFAULT_LIMIT)
    except ValueError:
        return DEFAULT_LIMIT
    return max(1, min(limit, MAX_LIMIT))


def _depth(request):
    try:
        depth = int(request.GET.get("depth") or 1)
    except ValueError:
        return 1
    return max(1, min(depth, MAX_TREE_DEPTH))


def _order_by(request, default):
    field = SORT_FIELDS.get(request.GET.get("sort") or "", default)
    if request.GET.get("reverse") == "true":
        return field[1:] if field.startswith("-") else f"-{field}"
    return field


def _names(request, parameter):
    return [name.strip() for name in (request.GET.get(parameter) or "").split(",") if name.strip()]


class PageQueryEndpoint(BaseAPIView):
    """Read-only page queries backing the editor's query block.

    One endpoint for every kind, because the block is a single node whose
    ``kind`` attribute picks the query. Scoped to the workspace rather than a
    project: the Confluence macros it replaces query across spaces, so a
    project-only endpoint would be wrong for most of their uses.
    """

    permission_classes = [WorkspaceEntityPermission]
    use_read_replica = True

    @extend_schema(parameters=PAGE_QUERY_PARAMETERS, filters=False, responses={200: PageQueryResponse})
    def get(self, request, slug):
        kind = request.GET.get("kind") or "recent"
        handler = {
            "tree": self.tree,
            "index": self.index,
            "recent": self.recent,
            "search": self.search,
            "contributors": self.contributors,
            "by-label": self.by_label,
            "label-list": self.label_list,
            "page-properties": self.page_properties,
            "task-report": self.task_report,
            "decision-report": self.decision_report,
            "acknowledgement-report": self.acknowledgement_report,
        }.get(kind)
        if handler is None:
            return Response({"error": f"Unknown query kind '{kind}'"}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"results": handler(request, slug)}, status=status.HTTP_200_OK)

    def accessible_pages(self, request, slug):
        """Every page in the workspace this user may see.

        Mirrors ``PageViewSet.get_queryset`` minus its project filter. The
        membership checks stay correlated subqueries rather than joins on
        purpose: joining pages x projects x members fans the row set out and
        forces a DISTINCT over every selected column, which is what made the
        project page list melt on large wikis.
        """
        member_pages = ProjectPage.objects.filter(
            page_id=OuterRef("pk"),
            project__project_projectmember__member=request.user,
            project__project_projectmember__is_active=True,
            project__archived_at__isnull=True,
        )
        # A guest of a project that hides its features sees only their own
        # pages there, the rule PageViewSet.list applies one project at a time.
        restricted_pages = ProjectPage.objects.filter(
            page_id=OuterRef("pk"),
            project__guest_view_all_features=False,
            project__project_projectmember__member=request.user,
            project__project_projectmember__role=ROLE.GUEST.value,
            project__project_projectmember__is_active=True,
        )
        return (
            Page.objects.filter(workspace__slug=slug, archived_at__isnull=True)
            .filter(Exists(member_pages))
            .filter(Q(owned_by=request.user) | Q(access=Page.PUBLIC_ACCESS))
            .filter(Q(owned_by=request.user) | ~Q(Exists(restricted_pages)))
        )

    def scoped(self, request, queryset):
        project_id = request.GET.get("project_id")
        if request.GET.get("scope") == "project" and project_id:
            in_project = ProjectPage.objects.filter(page_id=OuterRef("pk"), project_id=project_id)
            return queryset.filter(Exists(in_project))
        return queryset

    def listed(self, queryset):
        """Annotations and deferrals the compact page shape needs.

        The description columns are megabytes per row on real wikis and the
        ArrayAgg annotations force a GROUP BY over every selected column, so
        deferring them is not an optimisation but a requirement.
        """
        label_ids = Subquery(
            PageLabel.objects.filter(page_id=OuterRef("pk"))
            .values("page_id")
            .annotate(arr=ArrayAgg("label_id", distinct=True))
            .values("arr")
        )
        project_ids = Subquery(
            ProjectPage.objects.filter(page_id=OuterRef("pk"))
            .values("page_id")
            .annotate(arr=ArrayAgg("project_id", distinct=True))
            .values("arr")
        )
        return queryset.annotate(
            label_ids=Coalesce(label_ids, Value([], output_field=ArrayField(UUIDField()))),
            project_ids=Coalesce(project_ids, Value([], output_field=ArrayField(UUIDField()))),
        ).defer("description_json", "description_html", "description_binary", "description_stripped")

    def pages(self, request, queryset, default_sort):
        queryset = self.listed(self.scoped(request, queryset)).order_by(_order_by(request, default_sort))
        return PageQuerySerializer(queryset[: _limit(request)], many=True).data

    def recent(self, request, slug):
        return self.pages(request, self.accessible_pages(request, slug), "-updated_at")

    def index(self, request, slug):
        return self.pages(request, self.accessible_pages(request, slug), "name")

    def search(self, request, slug):
        query = (request.GET.get("search") or "").strip()
        if not query:
            return []
        return self.pages(request, self.accessible_pages(request, slug).filter(name__icontains=query), "name")

    def by_label(self, request, slug):
        names = _names(request, "labels")
        if not names:
            return []
        # Labels travel by name rather than id: the macros name them, and a
        # name spans projects and survives a re-import where an id does not.
        labelled = PageLabel.objects.filter(page_id=OuterRef("pk"), label__name__in=names)
        return self.pages(request, self.accessible_pages(request, slug).filter(Exists(labelled)), "-updated_at")

    def label_list(self, request, slug):
        labels = (
            Label.objects.filter(workspace__slug=slug, page_labels__isnull=False)
            .distinct()
            .order_by("name")[: _limit(request)]
        )
        return [{"id": label.id, "name": label.name} for label in labels]

    def page_properties(self, request, slug):
        """Pages plus the property values the block asks for as columns.

        The properties are read in one query over the whole result set rather
        than per page, so a fifty-row table is two queries and not fifty-one.
        """
        queryset = self.accessible_pages(request, slug)
        names = _names(request, "labels")
        if names:
            labelled = PageLabel.objects.filter(page_id=OuterRef("pk"), label__name__in=names)
            queryset = queryset.filter(Exists(labelled))

        pages = self.pages(request, queryset, "name")
        columns = _names(request, "columns")
        if not columns or not pages:
            return pages

        # Property names are matched case-insensitively: the macro spells the
        # column the way the author typed it into the summary, which is not
        # always how they typed it into the table.
        wanted = {name.lower(): name for name in columns}
        entries = (
            PageIndexEntry.objects.filter(page_id__in=[page["id"] for page in pages], kind=PageIndexEntry.PROPERTY)
            .annotate(name=Lower("key"))
            .filter(name__in=list(wanted))
            .values("page_id", "key", "value", "color")
        )

        properties, colors = defaultdict(dict), defaultdict(dict)
        for entry in entries:
            name = wanted.get(entry["key"].lower())
            if name and name not in properties[str(entry["page_id"])]:
                properties[str(entry["page_id"])][name] = entry["value"]
                if entry["color"]:
                    colors[str(entry["page_id"])][name] = entry["color"]

        # Owner and classification come from the page metadata, which is kept
        # current, rather than from the index of the imported table
        metadata_columns = {
            key: wanted[label] for key, labels in METADATA_COLUMNS.items() for label in labels if label in wanted
        }
        if metadata_columns:
            rows = Page.objects.filter(pk__in=[page["id"] for page in pages]).values_list(
                "id", "workspace_id", "metadata"
            )
            stored = {page_id: metadata for page_id, _, metadata in rows}
            workspace_id = next((workspace for _, workspace, _ in rows), None)
            names = page_metadata.owner_names(list(stored.values()), workspace_id=workspace_id, user=request.user)
            for page_id, metadata in stored.items():
                content = page_metadata.content_of(metadata)
                values = {
                    page_metadata.OWNER: names.get(page_metadata.owner_key(content[page_metadata.OWNER]), ""),
                    page_metadata.CLASSIFICATION: page_metadata.CLASSIFICATION_LABELS.get(
                        content[page_metadata.CLASSIFICATION], ""
                    ),
                }
                for key, column in metadata_columns.items():
                    if values[key]:
                        properties[str(page_id)][column] = values[key]
                        colors[str(page_id)].pop(column, None)

        for page in pages:
            # Colours are a parallel map so a plain value stays a plain string.
            page["properties"] = properties.get(str(page["id"]), {})
            page["property_colors"] = colors.get(str(page["id"]), {})
        return pages

    def _reported_pages(self, request, slug):
        """The pages a task or decision report draws from.

        A named root means that page and everything under it, which is what the
        Confluence report macros mean when they name a page.
        """
        accessible = self.accessible_pages(request, slug)
        names = _names(request, "labels")
        if names:
            labelled = PageLabel.objects.filter(page_id=OuterRef("pk"), label__name__in=names)
            accessible = accessible.filter(Exists(labelled))

        root_id = request.GET.get("root_page_id")
        if not root_id:
            return self.scoped(request, accessible)

        ids, frontier = {str(root_id)}, [root_id]
        for _ in range(MAX_TREE_DEPTH):
            if not frontier:
                break
            level = [
                str(page_id)
                for page_id in accessible.filter(parent_id__in=frontier).values_list("id", flat=True)
                if str(page_id) not in ids
            ]
            ids.update(level)
            frontier = level
        return accessible.filter(id__in=ids)

    def _report(self, request, slug, kind):
        entries = PageIndexEntry.objects.filter(kind=kind, page_id__in=self._reported_pages(request, slug).values("id"))
        if kind == PageIndexEntry.TASK and request.GET.get("status") in {"complete", "incomplete"}:
            entries = entries.filter(is_complete=request.GET.get("status") == "complete")

        # One project per row is enough to build the link back to the page, and
        # a page in several projects reaches the same document either way.
        project_id = Subquery(ProjectPage.objects.filter(page_id=OuterRef("page_id")).values("project_id")[:1])
        # Rows are grouped by the page they came from either way; only which
        # page comes first changes.
        order = "page__updated_at" if request.GET.get("sort") in {"modified", "created"} else "page__name"
        if request.GET.get("reverse") == "true":
            order = f"-{order}"

        rows = (
            entries.annotate(project_id=project_id)
            .order_by(order, "sort_order")
            .values("id", "value", "is_complete", "assignee_id", "due_date", "page_id", "page__name", "project_id")
        )
        return [
            {
                "id": row["id"],
                "value": row["value"],
                "is_complete": row["is_complete"],
                "assignee_id": row["assignee_id"],
                "due_date": row["due_date"],
                "page_id": row["page_id"],
                "page_name": row["page__name"],
                "project_id": row["project_id"],
            }
            for row in rows[: _limit(request)]
        ]

    def task_report(self, request, slug):
        return self._report(request, slug, PageIndexEntry.TASK)

    def decision_report(self, request, slug):
        return self._report(request, slug, PageIndexEntry.DECISION)

    def acknowledgement_report(self, request, slug):
        """Who has confirmed or passed the acknowledgement and quiz blocks of the reported pages.

        One row per page, block and expected person, from the blocks readers
        see (the version in force, or the body without approvals). A quiz
        manager of a page gets everyone's row; anyone else only their own.
        status=incomplete keeps people outdated or missing, complete those current.
        """
        has_block = Q(description_html__contains=f"<{page_quiz.BLOCK_TAG}")
        for version in ("approval__approved_version", "approval__baseline_version"):
            has_block |= Q(**{f"{version}__description_html__contains": f"<{page_quiz.BLOCK_TAG}"})
        project_id = Subquery(ProjectPage.objects.filter(page_id=OuterRef("pk")).values("project_id")[:1])
        order = "updated_at" if request.GET.get("sort") in {"modified", "created"} else "name"
        if request.GET.get("reverse") == "true":
            order = f"-{order}"
        pages = (
            self._reported_pages(request, slug)
            .filter(has_block)
            .annotate(report_project_id=project_id)
            .order_by(order, "id")
        )

        wanted = request.GET.get("status")
        limit = _limit(request)
        rows = []
        for page in pages:
            project = page.report_project_id
            if project is None:
                continue
            context = page_quiz.StatusContext(page, project)
            only = None if page_quiz.is_manager(request.user.id, page, project) else request.user.id
            for block in page_quiz.parse_blocks(page_quiz.source_html(page, project)):
                for row in page_quiz.status_rows(page, project, block.id, context, only_user_id=only):
                    if wanted == "incomplete" and row["status"] == page_quiz.CURRENT:
                        continue
                    if wanted == "complete" and row["status"] != page_quiz.CURRENT:
                        continue
                    rows.append(
                        {
                            **row,
                            "page_id": page.id,
                            "page_name": page.name,
                            "project_id": project,
                            "block_id": block.id,
                            "kind": block.kind,
                        }
                    )
                    if len(rows) >= limit:
                        return rows
        return rows

    def contributors(self, request, slug):
        rows = (
            self.scoped(request, self.accessible_pages(request, slug))
            .values("owned_by")
            .annotate(page_count=Count("id"))
            .order_by("-page_count")[: _limit(request)]
        )
        return [{"user_id": row["owned_by"], "page_count": row["page_count"]} for row in rows]

    def tree(self, request, slug):
        root_id = request.GET.get("root_page_id")
        if not root_id:
            return []
        accessible = self.listed(self.accessible_pages(request, slug))

        # One query per level, capped at MAX_TREE_DEPTH, rather than loading
        # every page in the workspace to walk it in Python.
        pages, seen, frontier = [], {str(root_id)}, [root_id]
        for _ in range(_depth(request)):
            if not frontier:
                break
            level = [
                page
                for page in accessible.filter(parent_id__in=frontier).order_by("name")
                # A parent cycle would otherwise revisit the same pages until
                # the depth cap.
                if str(page.id) not in seen
            ]
            seen.update(str(page.id) for page in level)
            pages.extend(level)
            frontier = [page.id for page in level]
        return PageQuerySerializer(pages, many=True).data
