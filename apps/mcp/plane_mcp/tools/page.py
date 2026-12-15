"""Pages of a project.

Upstream also serves workspace pages, page archiving, deletion, collections and
page-to-work-item links; this fork has none of those endpoints, so every action
here is project scoped.
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any, Literal

from fastmcp import FastMCP
from plane.models.pages import CreatePage, Page
from plane.models.query_params import PaginatedQueryParams

from plane_mcp.client import get_plane_client_context
from plane_mcp.toolkit import (
    Action,
    as_params,
    build_annotations,
    build_description,
    envelope,
    missing,
    needs,
    opt,
    page_params,
)

NAME = "page"
TITLE = "Pages"

QUIZ_MANAGERS = "page owner, project admins and approvers only"

ACTIONS = (
    Action("list", ("project_id",), ("cursor", "per_page"), read=True),
    Action("retrieve", ("project_id", "page_id"), read=True),
    Action(
        "create",
        ("project_id", "name", "description_html"),
        ("access", "color", "is_locked", "external_source", "external_id"),
    ),
    Action(
        "update",
        ("project_id", "page_id"),
        (
            "name",
            "description_html",
            "parent",
            "access",
            "color",
            "is_locked",
            "external_source",
            "external_id",
            "owner_kind",
            "owner_value",
            "classification",
            "managed",
        ),
        note="pass at least one field; only the fields you pass are changed",
    ),
    Action("list_versions", ("project_id", "page_id"), ("cursor", "per_page"), read=True),
    Action("retrieve_version", ("project_id", "page_id", "version_id"), read=True),
    Action(
        "submit_for_review",
        ("project_id", "page_id"),
        ("comment",),
        note="snapshots the page as it is now for the project's approvers",
    ),
    Action("approval_status", ("project_id", "page_id"), read=True),
    Action("list_approvals", ("project_id",), ("cursor", "per_page"), read=True),
    Action(
        "set_review_date",
        ("project_id", "page_id", "next_review_date"),
        ("comment",),
        note="page approvers and project admins only",
    ),
    Action(
        "snapshot",
        ("project_id", "page_id"),
        ("name", "label"),
        note="copies the page as it is now into a page under it that nobody can ever change",
    ),
    Action("list_quizzes", ("project_id", "page_id"), read=True),
    Action(
        "quiz_attempts",
        ("project_id",),
        ("page_id", "block_id", "user_id", "since", "cursor", "per_page"),
        read=True,
        note="every attempt in the project you may see, newest first, narrowed by the optional filters",
    ),
    Action("quiz_status", ("project_id", "page_id", "block_id"), read=True, note=QUIZ_MANAGERS),
    Action("quiz_key", ("project_id", "page_id", "block_id"), read=True, note=QUIZ_MANAGERS),
    Action(
        "set_quiz_key",
        ("project_id", "page_id", "block_id"),
        ("answers", "expected_users"),
        note='answers is a JSON object {"<question data-id>": "<right option data-id>"}; ' + QUIZ_MANAGERS,
    ),
)

FOOTER = (
    "description_html is the page body as HTML. update replaces the whole body, so retrieve the page "
    "first and send back the edited HTML; people who have the page open see the new body.\n"
    "access is the page access level: 0 public, 1 private. Only the page owner can change it.\n"
    "parent is the UUID of the page to nest under; parent=null moves the page to the top level.\n"
    "A locked page refuses every change except a new parent, unlocking included; unlock it in Plane.\n"
    "Managed pages are records an integration generates: managed=true (bot users only) locks the page for "
    "everyone but the calling bot, which keeps writing it; managed=false releases it. retrieve shows the bot "
    "as managed_by. Do not edit a managed page by hand; change its source.\n"
    "snapshot freezes a page for an audit or a management review: the copy, under the page, is titled "
    "'<page> - Snapshot <label or date>' unless a name is given, carries frozen_at and can never be changed.\n"
    "Each body change is kept as a version: list_versions lists them newest first without their "
    "bodies, retrieve_version returns one with the body it captured.\n"
    "Page metadata: owner and classification are document control fields of the page, returned by "
    "retrieve as metadata. To set the owner pass owner_kind member (owner_value: user id), page "
    "(owner_value: page id, e.g. a role page) or text (owner_value: the owner in words); owner_kind=null "
    "clears it. classification is public, internal, confidential or strictly_confidential; null clears it. "
    "They are part of the page's content: changing them is recorded as a version and, with approvals, "
    "shows as an unapproved change.\n"
    "Approvals, for projects with the page_approvals feature: submit_for_review puts the page in review; "
    "approval_status returns its status (draft, in_review, approved, rejected, baseline), the version in force, "
    "the next review date and the approval log; list_approvals is the document register of the project. "
    "A baseline (status baseline, in_force_kind baseline, event baselined) is content put in force without "
    "review when approvals were switched on: it is not an approval and names no approver; legacy_note and "
    "legacy_* carry what the page recorded before (e.g. Confluence), as text. "
    "Approving, rejecting and baselining cannot be done here: decisions need a person in the Paperplane app, "
    "baselines a project admin in the app. "
    "next_review_date is YYYY-MM-DD.\n"
    'Acknowledgement and quiz blocks are page content: <quiz-block-component pass-mark="8"><p>intro</p>'
    "<quiz-question-component><p>question</p><quiz-option-component><p>option</p></quiz-option-component>"
    "... (2 to 8 options)</quiz-question-component>...</quiz-block-component>. Without questions the block is "
    "an acknowledgement (the paragraphs are what people confirm). Write it with create or update; the server "
    "gives every block, question and option a data-id, so retrieve the page afterwards and use those ids. "
    "set_quiz_key saves the answer key (answers, a JSON object: question data-id to the data-id of its right "
    "option) and who "
    "must take it (expected_users; empty means every project member); fields left out keep their value. The "
    "key is not content: it needs no new approval and never appears in the page. People confirm and take "
    "quizzes in the Paperplane app only, never here. list_quizzes lists a page's blocks; quiz_status lists "
    "each expected person as current (confirmed or passed on the version in force, or on a revision the "
    "approver marked editorial since), outdated (on an earlier version) or missing; quiz_attempts lists the "
    "attempts with score and wrong questions, for a block or the whole project (since is an ISO date or time)."
)

# the latest approval events approval_status returns with the status
APPROVAL_EVENTS_SHOWN = 50

LEGACY = {
    "list_pages": "list",
    "retrieve_page": "retrieve",
    "create_page": "create",
}


def register(mcp: FastMCP) -> None:
    @mcp.tool(
        name=NAME,
        description=build_description("Pages of a project.", ACTIONS, FOOTER),
        annotations=build_annotations(TITLE, ACTIONS),
    )
    def page(
        action: Literal[
            "list",
            "retrieve",
            "create",
            "update",
            "list_versions",
            "retrieve_version",
            "submit_for_review",
            "approval_status",
            "list_approvals",
            "set_review_date",
            "snapshot",
            "list_quizzes",
            "quiz_attempts",
            "quiz_status",
            "quiz_key",
            "set_quiz_key",
        ],
        project_id: str = "",
        page_id: str = "",
        version_id: str = "",
        name: str = "",
        description_html: str = "",
        # "" leaves the parent alone; None is a real value that moves the page to the top level.
        parent: str | None = "",
        # Left unset rather than defaulted: 0 is a real access level.
        access: int | None = None,
        color: str = "",
        is_locked: bool | None = None,
        external_source: str = "",
        external_id: str = "",
        # "" leaves the field alone; None clears it.
        owner_kind: Literal["member", "page", "text", ""] | None = "",
        owner_value: str = "",
        classification: Literal["public", "internal", "confidential", "strictly_confidential", ""] | None = "",
        managed: bool | None = None,
        label: str = "",
        comment: str = "",
        next_review_date: str = "",
        block_id: str = "",
        answers: str = "",
        expected_users: list[str] | None = None,
        user_id: str = "",
        since: str = "",
        cursor: str = "",
        per_page: int = 0,
    ) -> Page | dict[str, Any] | str | None:
        client, workspace_slug = get_plane_client_context()

        if not project_id:
            return missing(action, "project_id")

        if action == "list":
            response = client.pages.list_project_pages(
                workspace_slug=workspace_slug,
                project_id=project_id,
                params=as_params(PaginatedQueryParams, cursor=cursor, per_page=per_page),
            )
            return envelope(response)

        if action == "list_approvals":
            return envelope(
                client.pages._get(
                    f"{workspace_slug}/projects/{project_id}/page-approvals", params=page_params(cursor, per_page)
                )
            )

        # Quiz results and keys have no plane-sdk calls. There is deliberately no way to take a quiz or
        # confirm: the API only records those from a person signed in to the app.
        if action == "quiz_attempts":
            params = page_params(cursor, per_page, page_id=page_id, block_id=block_id, user_id=user_id, since=since)
            return envelope(client.pages._get(f"{workspace_slug}/projects/{project_id}/quiz-attempts", params=params))

        if action == "create":
            if error := needs(action, name=name, description_html=description_html):
                return error
            return client.pages.create_project_page(
                workspace_slug=workspace_slug,
                project_id=project_id,
                data=CreatePage(
                    name=name,
                    description_html=description_html,
                    access=access,
                    color=opt(color),
                    is_locked=is_locked,
                    external_id=opt(external_id),
                    external_source=opt(external_source),
                ),
            )

        if not page_id:
            return missing(action, "page_id")
        path = f"{workspace_slug}/projects/{project_id}/pages/{page_id}"

        if action == "retrieve":
            return client.pages.retrieve_project_page(
                workspace_slug=workspace_slug, project_id=project_id, page_id=page_id
            )

        # plane-sdk's update_project_page sends PUT and spells the parent parent_id, and it has no version
        # calls. This fork's v1 API takes PATCH with `parent`, so these actions use its request helpers.
        if action == "update":
            fields = {
                "name": opt(name),
                "description_html": opt(description_html),
                "access": access,
                "color": opt(color),
                "is_locked": is_locked,
                "managed": managed,
                "external_source": opt(external_source),
                "external_id": opt(external_id),
            }
            data: dict[str, Any] = {field: value for field, value in fields.items() if value is not None}
            if parent != "":
                data["parent"] = parent
            if owner_kind is None:
                data["owner"] = None
            elif owner_kind:
                if not owner_value:
                    return missing(action, "owner_value")
                key = "text" if owner_kind == "text" else "id"
                data["owner"] = {"kind": owner_kind, key: owner_value}
            if classification != "":
                data["classification"] = classification
            if not data:
                return missing(action, "a field to change")
            return client.pages._patch(path, data)

        # Approvals have no plane-sdk calls. There is deliberately no approve or reject: the API only
        # takes those from a person signed in to the app.
        if action == "submit_for_review":
            return client.pages._post(f"{path}/approval/submit", {"comment": comment})

        if action == "approval_status":
            approval = client.pages._get(f"{path}/approval")
            events = client.pages._get(f"{path}/approval/events", params={"per_page": APPROVAL_EVENTS_SHOWN})
            return {"approval": approval, "events": events.get("results") if isinstance(events, dict) else events}

        if action == "set_review_date":
            if not next_review_date:
                return missing(action, "next_review_date")
            try:
                date.fromisoformat(next_review_date)
            except ValueError:
                return f"Error: next_review_date must be a date as YYYY-MM-DD, not {next_review_date!r}"
            return client.pages._post(
                f"{path}/approval/review-date", {"next_review_date": next_review_date, "comment": comment}
            )

        if action == "snapshot":
            body = {field: value for field, value in {"name": name, "label": label}.items() if value}
            return client.pages._post(f"{path}/snapshot", body)

        if action == "list_quizzes":
            return client.pages._get(f"{path}/quizzes")

        if action in ("quiz_status", "quiz_key", "set_quiz_key"):
            if not block_id:
                return missing(action, "block_id")
            quiz = f"{path}/quizzes/{block_id}"
            if action == "quiz_status":
                return client.pages._get(f"{quiz}/status")
            if action == "quiz_key":
                return client.pages._get(f"{quiz}/key", params={"history": "true"})
            body: dict[str, Any] = {}
            if answers:
                try:
                    parsed = json.loads(answers)
                except ValueError:
                    parsed = None
                if not isinstance(parsed, dict) or not all(
                    isinstance(key, str) and isinstance(value, str) for key, value in parsed.items()
                ):
                    return 'Error: answers must be a JSON object such as {"<question id>": "<option id>"}.'
                body["answers"] = parsed
            if expected_users is not None:
                body["expected_users"] = expected_users
            if not body:
                return missing(action, "answers or expected_users")
            return client.pages._patch(f"{quiz}/key", body)

        if action == "list_versions":
            return envelope(client.pages._get(f"{path}/versions", params=page_params(cursor, per_page)))

        if not version_id:
            return missing(action, "version_id")
        return client.pages._get(f"{path}/versions/{version_id}")
