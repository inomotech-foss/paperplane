# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from plane.db.models import (
    Issue,
    Label,
    Page,
    PageIndexEntry,
    PageLabel,
    PageVersion,
    Project,
    ProjectMember,
    ProjectPage,
    State,
    User,
    Workspace,
    WorkspaceMember,
)
from plane.db.models.state import DEFAULT_STATES
from plane.utils import page_metadata
from plane.utils.content_validator import validate_html_content
from plane.utils.issue_type import link_starter_type
from plane.utils.live_content import notify_live_content_replaced, replaced_description

from ..users import UserMatcher
from .assets import AttachmentUploader
from .document_status import extract_document_status
from .backup import CONTAINER_TYPES, ConfluenceBackup, order_parents_first, sibling_sort_orders, space_keys
from .jira import derive_base_urls
from .naming import project_identifier, project_name
from .resolvers import ConversionResult, ResolvedJiraIssue, ResolvedPage, ResolvedUser, Resolvers
from .storage import storage_to_html
from .text import page_text, same_text, text_diff

_ACCOUNT_ID = re.compile(r'ri:account-id="([^"]+)"')

# What the Jira loader stamps on every work item it creates.
_JIRA_EXTERNAL_SOURCE = "jira"

# The loader writes the backup's own timestamp back onto a page, so anything
# later than that is an edit made in Plane. The slack absorbs rounding.
_EDIT_SLACK = timedelta(seconds=1)

PLACEHOLDER_HTML = (
    "<p>This page stands in for a Confluence folder or database the export did not include. "
    "Rename it and move it where it belongs.</p>"
)

# A folder (or database) the backup holds becomes an empty page its pages hang
# under, marked with an icon since Plane has no folder of its own.
CONTAINER_HTML = "<p></p>"
CONTAINER_LOGOS = {
    "folder": {"in_use": "emoji", "emoji": {"value": "128193"}},
    "database": {"in_use": "emoji", "emoji": {"value": "128451"}},
}

# Part of the placeholder text, as it appears in an opened page's binary document.
_PLACEHOLDER_MARK = b"stands in for a Confluence folder or database"


def _is_placeholder(markup):
    # The editor rewrites markup on save, so only the words identify it.
    return same_text(markup, PLACEHOLDER_HTML)


def _shows_placeholder(markup, binary):
    """True if a page or version body shows the placeholder text.

    The editor prefers the binary document, so an empty HTML body with a
    binary that still holds the text counts too.
    """
    if _is_placeholder(markup):
        return True
    return same_text(markup, CONTAINER_HTML) and binary is not None and _PLACEHOLDER_MARK in bytes(binary)


def _holds_placeholder(markup):
    """True if the placeholder text is still there next to text written in Plane."""
    return any(_PLACEHOLDER_MARK.decode() in line for line in page_text(markup))


@dataclass(frozen=True)
class Change:
    """One structural change the run makes (or, on a dry run, would make)."""

    kind: str
    title: str
    detail: str = ""


@dataclass
class ImportSummary:
    project_id: str = None
    project_name: str = ""
    created: int = 0
    updated: int = 0
    roots: int = 0
    containers: int = 0
    # Folders and databases the backup holds, and what the run did to them.
    folders: int = 0
    folders_created: int = 0
    placeholders_replaced: int = 0
    folders_repaired: int = 0
    reparented: int = 0
    archived: int = 0
    locally_edited: int = 0
    kept: int = 0
    skipped_deleted: int = 0
    # Set when the whole space was left alone, with the reason.
    skipped: str = ""
    reordered: int = 0
    owner_granted: bool = False
    changes: list = field(default_factory=list)
    attributed: int = 0
    unmapped_authors: set = field(default_factory=set)
    placeholders: int = 0
    # Display names of accounts that matched no Plane user.
    unmatched_accounts: set = field(default_factory=set)
    unsupported_macros: Counter = field(default_factory=Counter)
    unresolved_pages: set = field(default_factory=set)
    unresolved_wiki_urls: set = field(default_factory=set)
    unresolved_attachments: set = field(default_factory=set)
    unsupported_attachments: set = field(default_factory=set)
    attachments: int = 0
    attachments_skipped: bool = False
    labels: int = 0
    index_entries: int = 0
    dropped_layouts: int = 0
    downgraded: Counter = field(default_factory=Counter)
    dropped_chrome: Counter = field(default_factory=Counter)

    def absorb(self, result):
        self.unsupported_macros.update(result.unsupported_macros)
        self.unresolved_pages |= result.unresolved_pages
        self.unresolved_wiki_urls |= result.unresolved_wiki_urls
        self.unresolved_attachments |= result.unresolved_attachments
        self.dropped_layouts += result.dropped_layouts
        self.downgraded.update(result.downgraded)
        self.dropped_chrome.update(result.dropped_chrome)


class ConfluenceLoader:
    """Loads a backed-up Confluence space into a Plane project.

    Writes through the ORM rather than the REST API so original authorship and
    timestamps can be preserved. Idempotent on
    ``(external_source, external_id)``: a re-run updates in place.
    """

    EXTERNAL_SOURCE = "confluence"

    def __init__(
        self,
        workspace_slug,
        actor,
        backup,
        page_url_template="/{slug}/projects/{project}/pages/{page}/",
        storage=None,
        jira_base_urls=None,
        user_rules=None,
    ):
        self.workspace = Workspace.objects.get(slug=workspace_slug)
        self.actor = actor
        self.backup = backup
        self.user_rules = user_rules
        self.page_url_template = page_url_template
        self.storage = storage
        self.jira_base_urls = jira_base_urls if jira_base_urls is not None else settings.CONFLUENCE_JIRA_BASE_URLS
        self.site = backup.site()
        self.jira_project_keys = backup.jira_project_keys()

    def run(self, dry_run=False, structure_only=False, folders_only=False, take=(), diff_dir=None):
        """Load the space.

        A page whose readable text was changed in Plane keeps its body unless
        its Confluence id is in ``take``. With ``diff_dir`` the plan writes
        each such difference to a file. ``structure_only`` repairs parents,
        order, archive flags and placeholders but rewrites no existing body.
        ``folders_only`` touches folder pages and the pages in placeholders
        only, see ``_load_folders``.
        """
        summary = ImportSummary()
        space = self.backup.space()
        if self._project_deleted(space):
            summary.skipped = "project was deleted in Plane"
            return summary
        pages = order_parents_first(self.backup.pages())
        orders = sibling_sort_orders(pages)

        if folders_only:
            project = self._imported_project(space)
            if project is None:
                summary.skipped = "space was never imported"
                return summary
            summary.project_id = str(project.id)
            summary.project_name = project.name
            with transaction.atomic():
                self._load_folders(project, pages, orders, summary)
                if dry_run:
                    transaction.set_rollback(True)
            return summary

        with transaction.atomic():
            users = self._user_map(pages, summary, extra={self.backup.space_owner_id()})
            project = self._get_or_create_project(space, users, summary)
            summary.project_id = str(project.id)
            summary.project_name = project.name

            # Two passes: Confluence links pages by title, so no link can be
            # rewritten until every page in the space has an id.
            records, created, touched = self._upsert_pages(project, pages, orders, users, summary)
            self._write_bodies(
                project,
                pages,
                records,
                users,
                summary,
                dry_run,
                only=created if structure_only else None,
                created=created,
                touched=touched,
                take=set(take),
                diff_dir=diff_dir,
            )

            if dry_run:
                transaction.set_rollback(True)

        return summary

    def _referenced_accounts(self, pages):
        """Accounts this space actually names, as authors or in a mention.

        Bounds placeholder creation: the backup's account map spans every space
        and most of it is irrelevant to any one of them.
        """
        found = {page.author_id for page in pages if page.author_id}
        for page in pages:
            found.update(_ACCOUNT_ID.findall(page.body))
        return found

    def _user_map(self, pages, summary=None, extra=()):
        """Confluence accountId -> Plane user, matched on email then display name.

        Anything still unmatched gets a placeholder account, so a page keeps its
        original author and a mention keeps its name rather than collapsing onto
        whoever ran the import. ``extra`` names accounts to map besides the
        ones the pages reference, such as the space owner.
        """
        accounts = self.backup.users()
        if not accounts:
            return {}

        members = User.objects.filter(
            member_workspace__workspace=self.workspace, member_workspace__is_active=True
        ).distinct()
        matcher = UserMatcher(members, self.user_rules)

        referenced = self._referenced_accounts(pages) | {account for account in extra if account}
        mapping = {}
        for account_id, account in accounts.items():
            match = matcher.match(account)
            if match is None and account_id not in referenced:
                continue
            if match is None and summary is not None:
                summary.unmatched_accounts.add(account.display_name or account_id)
            mapping[account_id] = match or self._placeholder_user(account, summary)
        return mapping

    def _placeholder_user(self, account, summary=None):
        """A stand-in for a Confluence account with no Plane user.

        The account is deactivated so it cannot sign in, but its membership is
        active because that is what the editor reads to render a mention.
        """
        email = (account.email or f"{account.account_id}@confluence.invalid").casefold().strip()
        name = account.display_name or email.split("@")[0]
        first, _, last = name.partition(" ")

        user = User.objects.filter(email=email).first()
        if user is None:
            user = User.objects.create(
                username=f"confluence-{account.account_id}"[:128],
                email=email,
                display_name=name,
                first_name=first,
                last_name=last,
                is_active=False,
                is_password_autoset=True,
            )
            if summary is not None:
                summary.placeholders += 1

        WorkspaceMember.objects.get_or_create(workspace=self.workspace, member=user, defaults={"role": 5})
        return user

    def _project_deleted(self, space):
        """True if this space's project was deleted in Plane and never recreated.

        A deletion is a decision; a re-run must not undo it.
        """
        external_id = str(space.get("id") or space.get("key") or self.backup.space_key)
        projects = Project.all_objects.filter(
            workspace=self.workspace, external_source=self.EXTERNAL_SOURCE, external_id=external_id
        )
        return (
            projects.filter(deleted_at__isnull=False).exists() and not projects.filter(deleted_at__isnull=True).exists()
        )

    def _imported_project(self, space):
        return Project.objects.filter(
            workspace=self.workspace,
            external_source=self.EXTERNAL_SOURCE,
            external_id=str(space.get("id") or space.get("key") or self.backup.space_key),
        ).first()

    def _get_or_create_project(self, space, users=None, summary=None):
        """The project for this space, created on first sight.

        Everything set here is set on create only: a re-import must never
        revert an admin's choice. A space that was archived in Confluence
        starts archived, and the space owner becomes a project admin so a
        personal space reaches the one person it belongs to.
        """
        existing = self._imported_project(space)
        if existing:
            return existing

        identifier_key = space.get("key") or self.backup.space_key

        existing_projects = Project.objects.filter(workspace=self.workspace)
        taken = set(existing_projects.values_list("identifier", flat=True))
        taken_names = set(existing_projects.values_list("name", flat=True))
        project = Project.objects.create(
            workspace=self.workspace,
            name=project_name(space.get("name"), identifier_key, taken=taken_names),
            identifier=project_identifier(identifier_key, taken),
            description=f"Imported from Confluence space {identifier_key}",
            external_source=self.EXTERNAL_SOURCE,
            external_id=str(space.get("id") or identifier_key),
            # The backup carries no permission data, so a fresh import must default
            # to private and wiki-only rather than public with work items exposed.
            # Only set on create: a re-import must never revert an admin's choice.
            network=0,
            issue_view=False,
            archived_at=timezone.now() if self.backup.space_status() == "archived" else None,
        )
        ProjectMember.objects.get_or_create(project=project, member=self.actor, defaults={"role": 20})
        owner = (users or {}).get(self.backup.space_owner_id())
        if owner is not None and owner.is_active and owner != self.actor:
            ProjectMember.objects.get_or_create(project=project, member=owner, defaults={"role": 20})
            if summary is not None:
                summary.owner_granted = True
        State.objects.bulk_create(
            [
                State(
                    name=state["name"],
                    color=state["color"],
                    project=project,
                    sequence=state["sequence"],
                    workspace=self.workspace,
                    group=state["group"],
                    default=state.get("default", False),
                )
                for state in DEFAULT_STATES
            ]
        )
        link_starter_type(project)
        return project

    def _upsert_labels(self, pages):
        """Confluence labels become workspace-level labels.

        ``Label`` allows a null project and enforces name uniqueness in that
        case, so one label spans every space that used it, which is what a
        cross-space label query needs. The uniqueness constraint also makes a
        re-run idempotent without a lookup table.
        """
        names = {name for page in pages for name in page.labels}
        if not names:
            return {}

        labels = {
            label.name: label
            for label in Label.objects.filter(workspace=self.workspace, project__isnull=True, name__in=names)
        }
        for name in sorted(names - set(labels)):
            labels[name] = Label.objects.create(
                workspace=self.workspace,
                project=None,
                name=name,
                external_source=self.EXTERNAL_SOURCE,
                external_id=name,
            )
        return labels

    def _link_labels(self, record, names, labels, summary):
        wanted = {labels[name].id for name in names if name in labels}
        if not wanted:
            return

        linked = set(PageLabel.objects.filter(page=record).values_list("label_id", flat=True))
        for label_id in wanted - linked:
            PageLabel.objects.create(page=record, label_id=label_id, workspace=self.workspace)
            summary.labels += 1

    @staticmethod
    def _parent_name(parent):
        if parent is None:
            return "root"
        if isinstance(parent, Page):
            return parent.name
        return Page.objects.filter(pk=parent).values_list("name", flat=True).first() or "root"

    @staticmethod
    def _locally_edited(record, page):
        if page.container and _is_placeholder(record.description_html):
            # A placeholder from a run without the folder: its dates are made
            # up from its pages, so only a rename by hand counts as an edit.
            return record.name != page.placeholder_title
        return bool(page.updated_at and record.updated_at and record.updated_at > page.updated_at + _EDIT_SLACK)

    def _upsert_pages(self, project, pages, orders, users, summary, records=None, keeps_place=None):
        """Create or refresh every page row.

        Structure (parent, order, archive flag) follows the backup, except for
        an existing record ``keeps_place`` is true for. Title, owner and
        timestamps are left alone on a page someone touched in Plane since the
        import. Whether its body is kept is decided by content in the body
        pass. A page deleted in Plane stays deleted. ``records`` holds rows a
        parent can be found among besides the ones upserted here. Returns the
        records plus the ids created and touched.
        """
        labels = self._upsert_labels(pages)
        records = {} if records is None else records
        created, touched = set(), set()
        for page in pages:
            owner = users.get(page.author_id)
            if owner is None and page.author_id and not page.placeholder:
                summary.unmapped_authors.add(page.author_id)

            rows = Page.all_objects.filter(
                workspace=self.workspace,
                external_source=self.EXTERNAL_SOURCE,
                external_id=page.id,
            )
            record = rows.filter(deleted_at__isnull=True).first()
            local_updated_at = None
            follows_backup = record is None or keeps_place is None or not keeps_place(record)

            if record is None and rows.exists():
                summary.skipped_deleted += 1
                summary.changes.append(Change("skip", page.title, "deleted in Plane"))
                continue

            if record is None:
                record = Page(
                    workspace=self.workspace,
                    name=page.title,
                    owned_by=owner or self.actor,
                    access=Page.PUBLIC_ACCESS,
                    external_source=self.EXTERNAL_SOURCE,
                    external_id=page.id,
                )
                created.add(page.id)
                summary.created += 1
                if page.container:
                    summary.folders_created += 1
                summary.changes.append(
                    Change("create", page.title, "placeholder" if page.placeholder else page.container or "")
                )
            elif self._locally_edited(record, page):
                local_updated_at = record.updated_at
                touched.add(page.id)
                summary.locally_edited += 1
                summary.updated += 1
            else:
                if record.name != page.title:
                    summary.changes.append(Change("rename", record.name, page.title))
                record.name = page.title
                record.owned_by = owner or self.actor
                summary.updated += 1

            if owner is not None:
                summary.attributed += 1
            if page.placeholder:
                summary.containers += 1
            if page.container:
                summary.folders += 1
                # the folder icon, unless someone picked another one
                if not record.logo_props:
                    record.logo_props = CONTAINER_LOGOS.get(page.container, {})

            if follows_backup:
                parent = records.get(page.parent_id)
                sort_order = orders.get(page.id, record.sort_order)
                if page.id not in created:
                    if record.parent_id != (parent.pk if parent else None):
                        summary.changes.append(
                            Change(
                                "move",
                                page.title,
                                f"{self._parent_name(record.parent_id)} -> {self._parent_name(parent)}",
                            )
                        )
                    if record.sort_order != sort_order:
                        summary.reordered += 1
                record.parent = parent
                record.sort_order = sort_order
            if record.parent_id is None:
                summary.roots += 1
            # Archived in Confluence means archived here; never the reverse,
            # since an admin may have archived or restored a page by hand.
            if page.archived and record.archived_at is None:
                record.archived_at = (page.updated_at or timezone.now()).date()
                summary.archived += 1
                summary.changes.append(Change("archive", page.title))
            record.save(disable_auto_set_user=True)
            ProjectPage.objects.get_or_create(project=project, page=record, workspace=self.workspace)
            self._link_labels(record, page.labels, labels, summary)

            # auto_now_add / auto_now win on save(), so the real Confluence
            # timestamps have to be written with an UPDATE. An edited page keeps
            # its own updated_at, which is what marks it as edited next time.
            Page.objects.filter(pk=record.pk).update(
                created_at=page.created_at, updated_at=local_updated_at or page.updated_at
            )
            records[page.id] = record

        return records, created, touched

    def _load_folders(self, project, pages, orders, summary):
        """Create, replace or repair folder pages and leave every other page be.

        A folder page takes its place from the backup when it is new, or when
        it replaces a placeholder that is still at the root, where the import
        put it. A page moves to its backup parent only if it sits in a
        placeholder, where the import put it. Every other page keeps its
        parent and order.
        """
        containers = [page for page in pages if page.container]
        container_ids = {page.id for page in containers}
        existing = Page.objects.filter(
            workspace=self.workspace,
            external_source=self.EXTERNAL_SOURCE,
            external_id__in=[page.id for page in pages],
            project_pages__project=project,
        ).distinct()
        records, placeholders = {}, set()
        for record in existing:
            if record.external_id.startswith(CONTAINER_TYPES) and _is_placeholder(record.description_html):
                placeholders.add(record.pk)
            if record.external_id not in container_ids:
                records[record.external_id] = record
        users = self._user_map(containers, summary)
        records, created, _ = self._upsert_pages(
            project,
            containers,
            orders,
            users,
            summary,
            records=records,
            keeps_place=lambda record: not (_is_placeholder(record.description_html) and record.parent_id is None),
        )
        for page in containers:
            if page.id in records:
                self._write_container_body(records[page.id], page, page.id in created, summary)
        self._reparent(pages, records, orders, placeholders, summary)

    def _reparent(self, pages, records, orders, placeholders, summary):
        """Move pages that sit in a placeholder to their backup parent."""
        for page in pages:
            record = records.get(page.id)
            if page.container or record is None or record.parent_id not in placeholders:
                continue
            parent = records.get(page.parent_id)
            if record.parent_id == (parent.pk if parent else None):
                continue
            summary.reparented += 1
            summary.changes.append(
                Change("move", page.title, f"{self._parent_name(record.parent_id)} -> {self._parent_name(parent)}")
            )
            # update() leaves updated_at alone, so the move is not taken for an edit
            Page.objects.filter(pk=record.pk).update(parent=parent, sort_order=orders.get(page.id, record.sort_order))

    def _space_keys_by_project(self):
        """Which Confluence space each imported project came from.

        The project stores the space id, so the backup's own space.json files
        are what turn it back into the key a link names.
        """
        keys_by_space_id = {}
        for key in space_keys(self.backup.root):
            space = ConfluenceBackup(self.backup.root, key).space()
            keys_by_space_id[str(space.get("id") or key)] = key

        return {
            project.id: keys_by_space_id[project.external_id]
            for project in Project.objects.filter(workspace=self.workspace, external_source=self.EXTERNAL_SOURCE)
            if project.external_id in keys_by_space_id
        }

    def _resolved(self, page_id, project_id, title):
        return ResolvedPage(
            id=str(page_id),
            url=self.page_url_template.format(slug=self.workspace.slug, project=project_id, page=page_id),
            title=title,
        )

    def _page_map(self, project, pages, records):
        """Confluence page title -> the Plane page it became.

        Titles cross spaces freely, so the map covers every Confluence page
        already in the workspace, keyed by title and by the space a link names.
        A space imported later fills in the links that pointed at it on the next
        run of the spaces that reference it.
        """
        space_keys_by_project = self._space_keys_by_project()
        page_map = {}

        for link in (
            ProjectPage.objects.filter(workspace=self.workspace, page__external_source=self.EXTERNAL_SOURCE)
            .exclude(project=project)
            .select_related("page")
        ):
            resolved = self._resolved(link.page.id, link.project_id, link.page.name)
            page_map[link.page.name] = resolved
            if link.page.external_id:
                page_map[("id", link.page.external_id)] = resolved
            space_key = space_keys_by_project.get(link.project_id)
            if space_key:
                page_map[(space_key, link.page.name)] = resolved

        for page in pages:
            record = records.get(page.id)
            if record is None:
                continue
            resolved = self._resolved(record.id, project.id, page.title)
            # This space wins a title it shares with another: a link that names
            # no space means the page next to it.
            page_map[page.title] = resolved
            page_map[(self.backup.space_key, page.title)] = resolved
            page_map[("id", str(page.id))] = resolved

        return page_map

    def _jira_issue_map(self):
        """Jira (project identifier, sequence id) -> the work item it became.

        ``Project.identifier`` is the Jira project key and ``Issue.sequence_id``
        is the number in a key such as ``DEMO-12``, so this is the whole
        lookup: no mapping table survives from the Jira import to consult.
        Scoped to ``external_source="jira"`` so a work item that merely shares
        a project identifier and sequence id, but that Jira never touched, is
        never matched.
        """
        return {
            (issue.project.identifier, issue.sequence_id): ResolvedJiraIssue(
                id=str(issue.id), project_id=str(issue.project_id), workspace_id=str(self.workspace.id)
            )
            for issue in Issue.objects.filter(
                workspace=self.workspace, external_source=_JIRA_EXTERNAL_SOURCE
            ).select_related("project")
        }

    def _write_bodies(
        self,
        project,
        pages,
        records,
        users,
        summary,
        dry_run,
        only=None,
        created=frozenset(),
        touched=frozenset(),
        take=frozenset(),
        diff_dir=None,
    ):
        """Convert and store every body in ``only`` (all pages by default).

        A page saved in Plane since the import (``touched``, judged by the
        timestamp before this run wrote anything) whose readable text differs
        from the conversion is kept, reported, and on request diffed to a
        file, unless ``take`` names it. Opening a page saves it, so the text
        decides; the timestamp only narrows which pages are compared.
        """
        user_map = {
            account_id: ResolvedUser(id=str(user.id), display_name=user.display_name)
            for account_id, user in users.items()
        }
        page_map = self._page_map(project, pages, records)
        # The setting wins: only the operator can name a server the backup
        # holds no evidence about.
        jira_base_urls = derive_base_urls(pages, self.site, self.jira_project_keys) | self.jira_base_urls
        jira_issues = self._jira_issue_map()

        # S3 writes are outside the transaction, so a dry run must not make any
        # or it would leave objects behind with no rows pointing at them.
        uploader = (
            None
            if dry_run
            else AttachmentUploader(self.workspace, project, self.backup, self.EXTERNAL_SOURCE, self.storage)
        )
        summary.attachments_skipped = dry_run

        for page in pages:
            record = records.get(page.id)
            if record is not None and page.container:
                self._write_container_body(record, page, page.id in created, summary)
                continue
            if record is None or (only is not None and page.id not in only):
                continue
            if page.placeholder:
                Page.objects.filter(pk=record.pk).update(description_html=PLACEHOLDER_HTML, updated_at=page.updated_at)
                self._seed_version(record, page, PLACEHOLDER_HTML)
                continue

            attachments = {} if uploader is None else uploader.upload_for_page(page.id, record, page.body)
            summary.attachments += len(attachments)

            # Attachments are per page, so the resolver set is rebuilt each time
            # while the space-wide user and page maps are shared.
            resolvers = Resolvers(
                users=user_map,
                attachments=attachments,
                pages=page_map,
                jira_base_urls=jira_base_urls,
                jira_issues=jira_issues,
            )
            result = storage_to_html(page.body, resolvers, ConversionResult(html=""))
            summary.absorb(result)

            is_valid, error, clean = validate_html_content(result.html)
            if not is_valid:
                raise ValueError(f"Page {page.id} ({page.title!r}) produced invalid HTML: {error}")

            description_html = clean or "<p></p>"
            # The Document status table becomes page metadata (owner, classification);
            # the approval it records is kept in metadata["legacy"] for the baseline.
            metadata = record.metadata or {}
            status = extract_document_status(description_html)
            if status is not None:
                is_valid, _error, converted = validate_html_content(status.html)
                if is_valid:
                    description_html = converted or "<p></p>"
                    metadata = page_metadata.from_document_status(
                        metadata, status, record.workspace_id, keep_legacy=True
                    )
            if page.id in touched and page.id not in take and not same_text(record.description_html, description_html):
                diff, added, removed = text_diff(description_html, record.description_html, "backup", "plane")
                summary.kept += 1
                summary.changes.append(Change("keep", page.title, f"+{added} -{removed} lines, id {page.id}"))
                if diff_dir:
                    path = Path(diff_dir) / f"{self.backup.space_key}-{page.id}.diff"
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(f"{page.title}\nplane page {record.pk}\n\n{diff}\n")
                continue
            # The editor prefers the binary document over the HTML once a page
            # has been opened, so a rewritten body only shows if the binary is
            # dropped and rebuilt from the HTML. Pages edited in Plane never
            # reach this point.
            Page.objects.filter(pk=record.pk).update(
                description_html=description_html,
                metadata=metadata,
                updated_at=page.updated_at,
                **replaced_description(),
            )
            notify_live_content_replaced(page=record.pk)
            self._seed_version(record, page, description_html, metadata)
            self._write_index(record, result, users, summary)

        if uploader is not None:
            summary.unsupported_attachments |= uploader.unsupported

    def _write_container_body(self, record, page, created, summary):
        """Empty a folder page that is new or still shows the placeholder text.

        Runs in every mode, since the placeholder text is nobody's. Text
        written into a folder page in Plane is kept. A page or version that
        was converted earlier but still shows the placeholder is repaired.
        """
        replaced = _is_placeholder(record.description_html)
        stale = _shows_placeholder(record.description_html, record.description_binary)
        if not (created or replaced or stale) and _holds_placeholder(record.description_html):
            summary.kept += 1
            summary.changes.append(Change("keep", record.name, "placeholder text plus edits"))
            return
        if created or stale:
            Page.objects.filter(pk=record.pk).update(
                description_html=CONTAINER_HTML, description_stripped="", **replaced_description()
            )
            notify_live_content_replaced(page=record.pk)
        versions = self._clean_placeholder_versions(record)
        if replaced:
            summary.placeholders_replaced += 1
            summary.changes.append(Change("replace", record.name, f"placeholder -> {page.container}"))
        elif not created and (stale or versions):
            summary.folders_repaired += 1
            detail = ", ".join(part for part, done in (("body", stale), (f"{versions} versions", versions)) if done)
            summary.changes.append(Change("repair", record.name, detail))
        self._seed_version(record, page, CONTAINER_HTML)

    @staticmethod
    def _clean_placeholder_versions(record):
        stale = [
            version.pk
            for version in PageVersion.objects.filter(page_id=record.pk).only(
                "id", "description_html", "description_binary"
            )
            if _shows_placeholder(version.description_html, version.description_binary)
        ]
        if stale:
            PageVersion.objects.filter(pk__in=stale).update(
                description_html=CONTAINER_HTML, description_binary=None, description_json={}, description_stripped=""
            )
        return len(stale)

    def _seed_version(self, record, page, description_html, metadata=None):
        """Give an imported page the one version the backup can support.

        Only for a page with no versions at all: one that has them carries
        its Confluence history, which is never rewritten. The version holds
        the HTML only: the record's binary and JSON may be stale.
        """
        if PageVersion.objects.filter(page_id=record.pk).exists():
            return

        PageVersion.objects.create(
            workspace=self.workspace,
            page_id=record.pk,
            owned_by_id=record.owned_by_id,
            last_saved_at=page.updated_at,
            description_html=description_html,
            metadata=metadata or {},
            description_json={},
            description_binary=None,
            sub_pages_data={},
        )

    def _write_index(self, record, result, users, summary):
        """Replace the page's queryable facts with the ones just extracted.

        Replaced rather than merged because a re-import is the whole page
        again: a property row deleted upstream has to disappear here too, and
        the entries carry no stable identity of their own to match on.
        """
        PageIndexEntry.objects.filter(page_id=record.pk).delete()
        if not result.index_entries:
            return

        rows = [
            PageIndexEntry(
                workspace=self.workspace,
                page_id=record.pk,
                kind=entry.kind,
                key=entry.key,
                value=entry.value,
                color=entry.colour,
                is_complete=entry.is_complete,
                assignee=users.get(entry.account_id),
                due_date=date.fromisoformat(entry.due_date) if entry.due_date else None,
                sort_order=entry.order,
            )
            for entry in result.index_entries
        ]
        PageIndexEntry.objects.bulk_create(rows, batch_size=500)
        summary.index_entries += len(rows)
