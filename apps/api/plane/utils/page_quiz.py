# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Acknowledgement and quiz blocks: the rules, in one place for the app API and API v1.

A block is page content:

    <quiz-block-component data-id="b1" pass-mark="8">
      <p>Intro or the statement to confirm</p>
      <quiz-question-component data-id="q1">
        <p>Question</p>
        <quiz-option-component data-id="o1"><p>Option</p></quiz-option-component>
        ...
      </quiz-question-component>
    </quiz-block-component>

A block without questions is an acknowledgement ("I have read and understood
this page"); a block with questions is a quiz, marked on the server against an
answer key that is not content (PageQuizKey). Every confirmation or attempt is
recorded against the page version it was made on (PageQuizAttempt): with
approvals on, the version in force; otherwise the version that holds the
current body.

Who may do what:
- take a quiz or confirm: project members and admins (not guests) who can read
  the page, in a human session (session cookie, no token, not a bot), on a
  page that is neither a snapshot nor archived.
- see their own attempts and status: anyone who may read the page.
- quiz managers (the page's owned_by, project admins, page approvers) see
  everyone's results and read and write the settings (key and expected
  people), from the app or with a token (API v1, MCP). The document owner in
  the page metadata is not a manager: any editor can change it.

Status of a person (status_rows): current when their latest qualifying
attempt (any confirmation, or a passed quiz) is on the version in force, or
every revision approved since was marked editorial; outdated when it is on
another version; missing when there is none.
"""

import uuid
from dataclasses import dataclass, field

from bs4 import BeautifulSoup
from django.db import transaction
from django.db.models import Q
from rest_framework import status

from plane.db.models import (
    Page,
    PageApproval,
    PageApprovalEvent,
    PageQuizAttempt,
    PageQuizKey,
    PageVersion,
    ProjectMember,
    User,
)
from plane.utils import page_approval
from plane.utils.page_approval import ApprovalError

BLOCK_TAG = "quiz-block-component"
QUESTION_TAG = "quiz-question-component"
OPTION_TAG = "quiz-option-component"
QUIZ_TAGS = (BLOCK_TAG, QUESTION_TAG, OPTION_TAG)
ID_ATTRIBUTE = "data-id"
PASS_MARK_ATTRIBUTE = "pass-mark"

# ProjectMember roles
MEMBER_ROLE = 15

CURRENT = "current"
OUTDATED = "outdated"
MISSING = "missing"
STATUS_CHOICES = ((CURRENT, "Current"), (OUTDATED, "Outdated"), (MISSING, "Missing"))


class QuizError(ApprovalError):
    """A refused quiz action, with the HTTP status and a stable code."""


def _refusal(code, message, http_status=status.HTTP_400_BAD_REQUEST):
    return QuizError(code, message, http_status)


# --- the blocks in a page body ------------------------------------------------


@dataclass
class Question:
    id: str
    options: list = field(default_factory=list)


@dataclass
class Block:
    id: str
    pass_mark: int | None
    questions: list = field(default_factory=list)

    @property
    def kind(self):
        return PageQuizAttempt.QUIZ if self.questions else PageQuizAttempt.ACKNOWLEDGEMENT

    @property
    def total(self):
        return len(self.questions)

    @property
    def required_score(self):
        """The pass mark, at most the number of questions; the number of questions when it is missing."""
        if self.pass_mark is None:
            return self.total
        return min(self.pass_mark, self.total)

    def options_of(self, question_id):
        for question in self.questions:
            if question.id == question_id:
                return question.options
        return None


def _children(node, tag):
    return [child for child in node.find_all(tag, recursive=False)]


def _pass_mark(value):
    try:
        mark = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return mark if mark >= 0 else None


def parse_blocks(html):
    """The acknowledgement and quiz blocks of a page body, in page order.

    Questions and options without a data-id cannot be answered or keyed, so
    they are left out. Blocks nested in other blocks are not blocks.
    """
    if not html or BLOCK_TAG not in html:
        return []
    soup = BeautifulSoup(html, "html.parser")
    blocks = []
    for node in soup.find_all(BLOCK_TAG):
        if node.find_parent(BLOCK_TAG) is not None or not node.get(ID_ATTRIBUTE):
            continue
        questions = []
        for question in _children(node, QUESTION_TAG):
            if not question.get(ID_ATTRIBUTE):
                continue
            options = [
                option.get(ID_ATTRIBUTE) for option in _children(question, OPTION_TAG) if option.get(ID_ATTRIBUTE)
            ]
            questions.append(Question(question.get(ID_ATTRIBUTE), options))
        blocks.append(Block(node.get(ID_ATTRIBUTE), _pass_mark(node.get(PASS_MARK_ATTRIBUTE)), questions))
    return blocks


def find_block(html, block_id):
    return next((block for block in parse_blocks(html) if block.id == str(block_id)), None)


def ensure_ids(html):
    """The body with a data-id on every quiz node, and no id used twice.

    The editor's UniqueID extension gives ids to nodes in the browser. A body
    written through the API has to carry them from the start, or the first
    browser to open the page would invent ids that no key set over the API
    matches. Returns the body unchanged when nothing was missing.
    """
    if not html or not any(tag in html for tag in QUIZ_TAGS):
        return html
    soup = BeautifulSoup(html, "html.parser")
    seen, changed = set(), False
    for node in soup.find_all(list(QUIZ_TAGS)):
        current = node.get(ID_ATTRIBUTE)
        if not current or current in seen:
            node[ID_ATTRIBUTE] = str(uuid.uuid4())
            changed = True
        seen.add(node[ID_ATTRIBUTE])
    return str(soup) if changed else html


# --- who may do what ----------------------------------------------------------


def is_manager(user_id, page, project_id):
    """The page's owned_by, a project admin or a page approver."""
    return (
        page.owned_by_id == user_id
        or page_approval.is_project_admin(user_id, project_id)
        or page_approval.is_approver(user_id, project_id)
    )


def require_manager(user_id, page, project_id):
    if not is_manager(user_id, page, project_id):
        raise _refusal(
            "NOT_A_MANAGER",
            "Only the page owner, project admins and page approvers can see results and answer keys",
            status.HTTP_403_FORBIDDEN,
        )


def is_participant(user_id, project_id):
    """An active project member or admin. Guests cannot take quizzes or confirm."""
    return ProjectMember.objects.filter(
        project_id=project_id, member_id=user_id, is_active=True, role__gte=MEMBER_ROLE
    ).exists()


def take_refusal(request, page, project_id):
    """Why this request may not take a quiz or confirm on this page, as a QuizError, or None."""
    if page.frozen_at is not None:
        return _refusal("PAGE_FROZEN", "This page is a snapshot: take this on the source page")
    if page.archived_at is not None:
        return _refusal("PAGE_ARCHIVED", "An archived page takes no confirmations or attempts")
    if not page_approval.is_human_session(request):
        return _refusal(
            "HUMAN_SESSION_REQUIRED",
            "Confirmations and quiz attempts need the person signed in to Paperplane",
            status.HTTP_403_FORBIDDEN,
        )
    if not is_participant(request.user.id, project_id):
        return _refusal(
            "NOT_A_PARTICIPANT", "Only project members can confirm or take a quiz", status.HTTP_403_FORBIDDEN
        )
    return None


# --- the version attempts are recorded against --------------------------------


@dataclass
class Target:
    """The version an attempt is recorded against, and what it rests on."""

    version: PageVersion | None
    in_force_kind: str
    revision: int | None
    approvals: bool

    @property
    def html(self):
        return self.version.description_html if self.version else None


def _approval(page):
    return PageApproval.objects.select_related("approved_version", "baseline_version").filter(page_id=page.id).first()


def current_version(page):
    """The latest version that holds the page body as it is now, or None."""
    return (
        PageVersion.objects.filter(page_id=page.id, description_html=page.description_html)
        .order_by("-last_saved_at")
        .first()
    )


def target(page, project_id):
    """Where attempts on the page go now, without writing anything.

    With approvals on, the version in force (None when nothing is). Otherwise
    the version holding the current body, which may not exist yet: version
    tracking runs in the background.
    """
    if page_approval.approvals_enabled(project_id):
        approval = _approval(page)
        if approval is None or approval.in_force_version_id is None:
            return Target(None, "", None, True)
        kind = approval.in_force_kind
        revision = approval.revision if kind == PageApproval.IN_FORCE_APPROVED else 0
        return Target(approval.in_force_version, kind, revision, True)
    return Target(current_version(page), "", None, False)


def source_html(page, project_id):
    """The body readers see: the version in force with approvals on, else the page body."""
    current = target(page, project_id)
    if current.approvals and current.version is not None:
        return current.version.description_html
    return page.description_html


# --- settings: answer key and expected people ---------------------------------


def current_key(page_id, block_id):
    return PageQuizKey.objects.filter(page_id=page_id, block_id=str(block_id)).order_by("-revision").first()


def key_history(page_id, block_id):
    return PageQuizKey.objects.filter(page_id=page_id, block_id=str(block_id)).order_by("-revision")


def key_complete(block, key):
    """Whether the key names a right option for every question of the block, or None for an acknowledgement."""
    if block is None or block.kind != PageQuizAttempt.QUIZ:
        return None
    answers = key.answers if key else {}
    return all(answers.get(question.id) in question.options for question in block.questions)


def _expected_users(value, project_id):
    ids = []
    for item in value:
        try:
            ids.append(str(uuid.UUID(str(item))))
        except ValueError:
            raise _refusal("INVALID_EXPECTED_USERS", f"{item!r} is not a user id")
    ids = list(dict.fromkeys(ids))
    eligible = {
        str(member)
        for member in ProjectMember.objects.filter(
            project_id=project_id, member_id__in=ids, is_active=True, role__gte=MEMBER_ROLE
        ).values_list("member_id", flat=True)
    }
    if set(ids) - eligible:
        raise _refusal(
            "INVALID_EXPECTED_USERS",
            "Expected people must be active project members or admins: " + ", ".join(sorted(set(ids) - eligible)),
        )
    return ids


def set_key(page, project_id, user, block_id, answers=None, expected_users=None):
    """Save a new revision of a block's settings. None keeps that part as it was.

    The block must be in the page body or in the version in force. Every
    answer must name a question of the block and one of its options, in
    either of the two. A key may be incomplete; key_complete says whether it
    covers the version attempts go to.
    """
    require_manager(user.id, page, project_id)
    block_id = str(block_id)
    structures = [
        block
        for block in (find_block(page.description_html, block_id), find_block(source_html(page, project_id), block_id))
        if block is not None
    ]
    if not structures:
        raise _refusal("NOT_A_QUIZ_BLOCK", "The page has no acknowledgement or quiz block with this id")
    if answers is not None:
        if not isinstance(answers, dict):
            raise _refusal("INVALID_ANSWERS", "answers maps question ids to option ids")
        for question_id, option_id in answers.items():
            if not any(option_id in (block.options_of(question_id) or ()) for block in structures):
                raise _refusal(
                    "INVALID_ANSWERS", f"{option_id!r} is not an option of question {question_id!r} in this block"
                )
    if expected_users is not None:
        expected_users = _expected_users(expected_users, project_id)

    with transaction.atomic():
        # one writer at a time, so revisions count up without gaps or clashes
        Page.objects.select_for_update().filter(pk=page.id).first()
        previous = current_key(page.id, block_id)
        return PageQuizKey.objects.create(
            workspace_id=page.workspace_id,
            project_id=project_id,
            page_id=page.id,
            block_id=block_id,
            revision=(previous.revision if previous else 0) + 1,
            answers={str(q): str(o) for q, o in answers.items()}
            if answers is not None
            else (previous.answers if previous else {}),
            expected_users=expected_users
            if expected_users is not None
            else (previous.expected_users if previous else []),
        )


# --- attempts -----------------------------------------------------------------


def user_display(user):
    name = " ".join(part for part in (user.first_name, user.last_name) if part) or user.display_name or ""
    return f"{name} <{user.email}>" if name else user.email


def _attempt_target(page, project_id, version_id, user):
    """The version to record an attempt against. Snapshots the body when approvals are off and no version holds it."""
    current = target(page, project_id)
    if current.approvals:
        if current.version is None:
            raise _refusal("VERSION_NOT_IN_FORCE", "Nothing is in force on this page yet", status.HTTP_409_CONFLICT)
        if version_id is not None and str(version_id) != str(current.version.id):
            raise _refusal(
                "VERSION_NOT_IN_FORCE",
                "Attempts are recorded against the version in force only",
                status.HTTP_409_CONFLICT,
            )
        return current
    if version_id is not None:
        if not PageVersion.objects.filter(
            pk=version_id, page_id=page.id, description_html=page.description_html
        ).exists():
            raise _refusal("VERSION_NOT_IN_FORCE", "The page has changed since this version", status.HTTP_409_CONFLICT)
        return Target(PageVersion.objects.get(pk=version_id), "", None, False)
    if current.version is None:
        current.version = page_approval.snapshot_version(page, user)
    return current


def mark(block, key, answers):
    """Score answers against the key: (score, wrong question ids, passed). Refuses incomplete or unknown answers."""
    if not isinstance(answers, dict):
        raise _refusal("INVALID_ANSWERS", "answers maps question ids to option ids")
    if not key_complete(block, key):
        raise _refusal(
            "KEY_INCOMPLETE",
            "The answer key does not cover every question of this version; ask the page owner",
            status.HTTP_409_CONFLICT,
        )
    questions = {question.id for question in block.questions}
    unknown = set(answers) - questions
    if unknown:
        raise _refusal("INVALID_ANSWERS", "Not questions of this block: " + ", ".join(sorted(unknown)))
    missing = [question.id for question in block.questions if not answers.get(question.id)]
    if missing:
        raise _refusal("ANSWERS_INCOMPLETE", "Answer every question: " + ", ".join(missing))
    for question in block.questions:
        if answers[question.id] not in question.options:
            raise _refusal("INVALID_ANSWERS", f"{answers[question.id]!r} is not an option of question {question.id!r}")
    wrong = [question.id for question in block.questions if answers[question.id] != key.answers.get(question.id)]
    score = block.total - len(wrong)
    return score, wrong, score >= block.required_score


def record_attempt(request, page, project_id, block_id, answers=None, version_id=None):
    """Mark and record a confirmation or a quiz attempt. Returns the PageQuizAttempt.

    The answers are checked against the block as it is in the version the
    attempt is recorded against, never against the draft.
    """
    refusal = take_refusal(request, page, project_id)
    if refusal:
        raise refusal
    user = request.user
    with transaction.atomic():
        current = _attempt_target(page, project_id, version_id, user)
        block = find_block(current.html, block_id)
        if block is None:
            raise _refusal(
                "NOT_A_QUIZ_BLOCK",
                "This version has no acknowledgement or quiz block with this id",
                status.HTTP_404_NOT_FOUND,
            )
        fields = {"answers": {}, "wrong": [], "score": None, "total": None, "pass_mark": None, "passed": True}
        key = None
        if block.kind == PageQuizAttempt.QUIZ:
            key = current_key(page.id, block.id)
            score, wrong, passed = mark(block, key, answers if answers is not None else {})
            fields = {
                "answers": {str(q): str(o) for q, o in answers.items()},
                "wrong": wrong,
                "score": score,
                "total": block.total,
                "pass_mark": block.required_score,
                "passed": passed,
            }
        return PageQuizAttempt.objects.create(
            workspace_id=page.workspace_id,
            project_id=project_id,
            page_id=page.id,
            block_id=block.id,
            kind=block.kind,
            user=user,
            user_display=user_display(user)[:255],
            version=current.version,
            in_force_kind=current.in_force_kind or "",
            revision=current.revision,
            key=key,
            **fields,
        )


def attempts_visible_to(user, page, project_id, block_id=None):
    """All attempts on the page for a manager; a person's own for everyone else."""
    attempts = PageQuizAttempt.objects.filter(page_id=page.id)
    if block_id is not None:
        attempts = attempts.filter(block_id=str(block_id))
    if not is_manager(user.id, page, project_id):
        attempts = attempts.filter(user_id=user.id)
    return attempts.order_by("-created_at")


def project_feed(user, slug, project_id):
    """Attempts in a project: on pages the user manages, and the user's own.

    Project admins and approvers manage every page; a page's owned_by manages
    that page. Only pages the user may read count.
    """
    attempts = PageQuizAttempt.objects.filter(
        project_id=project_id,
        workspace__slug=slug,
        page__project_pages__project_id=project_id,
        page__project_pages__deleted_at__isnull=True,
    ).filter(Q(page__access=Page.PUBLIC_ACCESS) | Q(page__owned_by_id=user.id))
    if not (page_approval.is_project_admin(user.id, project_id) or page_approval.is_approver(user.id, project_id)):
        attempts = attempts.filter(Q(page__owned_by_id=user.id) | Q(user_id=user.id))
    return attempts.distinct().order_by("-created_at")


# --- status -------------------------------------------------------------------


def _editorial_since(page_id, revision, in_force_revision):
    """Whether every revision approved after `revision`, up to the one in force, was marked editorial."""
    events = PageApprovalEvent.all_objects.filter(
        page_id=page_id,
        action=PageApprovalEvent.APPROVED,
        revision__gt=revision,
        revision__lte=in_force_revision,
    ).values_list("revision", "editorial")
    marked = dict(events)
    return all(marked.get(number, False) for number in range(revision + 1, in_force_revision + 1))


class StatusContext:
    """What deciding a person's status needs about the page, loaded once per page."""

    def __init__(self, page, project_id):
        self.page = page
        current = target(page, project_id)
        self.approvals = current.approvals
        self.in_force_version_id = current.version.id if current.version else None
        self.in_force_kind = current.in_force_kind
        self.revision = current.revision
        self._editorial = {}
        self._html = {}

    def _version_html(self, version_id):
        if version_id not in self._html:
            self._html[version_id] = (
                PageVersion.all_objects.filter(pk=version_id).values_list("description_html", flat=True).first()
            )
        return self._html[version_id]

    def is_current(self, attempt):
        if not self.approvals:
            return self._version_html(attempt.version_id) == self.page.description_html
        if self.in_force_version_id is None:
            return False
        if attempt.version_id == self.in_force_version_id:
            return True
        if attempt.revision is None or not attempt.in_force_kind:
            return False
        # the same revision in a new copy (its document status table moved into the metadata)
        if attempt.in_force_kind == self.in_force_kind and attempt.revision == self.revision:
            return True
        if self.in_force_kind != PageApproval.IN_FORCE_APPROVED or attempt.revision >= self.revision:
            return False
        if attempt.revision not in self._editorial:
            self._editorial[attempt.revision] = _editorial_since(self.page.id, attempt.revision, self.revision)
        return self._editorial[attempt.revision]


def _expected(key, project_id):
    """(ids of expected users, whether the list was set explicitly)."""
    if key is not None and key.expected_users:
        return [str(user_id) for user_id in key.expected_users], True
    members = ProjectMember.objects.filter(project_id=project_id, is_active=True, role__gte=MEMBER_ROLE).values_list(
        "member_id", flat=True
    )
    return [str(member) for member in members], False


def status_rows(page, project_id, block_id, context=None, only_user_id=None):
    """One row per expected person: their status for the block and a summary of their attempts.

    Expected people are the block's expected_users, or every active project
    member and admin when it lists nobody. Then people who left the project
    still appear with their last status, marked inactive.
    """
    block_id = str(block_id)
    context = context or StatusContext(page, project_id)
    expected, explicit = _expected(current_key(page.id, block_id), project_id)
    attempts = list(
        PageQuizAttempt.objects.filter(page_id=page.id, block_id=block_id, user__isnull=False).order_by("created_at")
    )
    by_user = {}
    for attempt in attempts:
        by_user.setdefault(str(attempt.user_id), []).append(attempt)
    people = list(expected)
    if not explicit:
        people += [user_id for user_id in by_user if user_id not in set(expected)]
    if only_user_id is not None:
        people = [user_id for user_id in people if user_id == str(only_user_id)]

    active = {
        str(member)
        for member in ProjectMember.objects.filter(
            project_id=project_id, member_id__in=people, is_active=True, role__gte=MEMBER_ROLE
        ).values_list("member_id", flat=True)
    }
    users = {str(user.id): user for user in User.objects.filter(pk__in=people)}

    rows = []
    for user_id in people:
        own = by_user.get(user_id, [])
        qualifying = [attempt for attempt in own if attempt.passed]
        latest = qualifying[-1] if qualifying else None
        if latest is None:
            row_status = MISSING
        else:
            row_status = CURRENT if context.is_current(latest) else OUTDATED
        scores = [attempt.score for attempt in own if attempt.score is not None]
        user = users.get(user_id)
        rows.append(
            {
                "user_id": user_id,
                "user_display": user_display(user) if user else (own[-1].user_display if own else ""),
                "is_active": user_id in active,
                "status": row_status,
                "confirmed_version": latest.version_id if latest else None,
                "confirmed_revision": latest.revision if latest else None,
                "confirmed_at": latest.created_at if latest else None,
                "first_passed_at": qualifying[0].created_at if qualifying else None,
                "best_score": max(scores) if scores else None,
                "total": own[-1].total if own else None,
                "attempts": len(own),
                "last_attempt_at": own[-1].created_at if own else None,
            }
        )
    return rows


def status_counts(rows):
    counts = {CURRENT: 0, OUTDATED: 0, MISSING: 0}
    for row in rows:
        counts[row["status"]] += 1
    return counts


def blocks_summary(page, project_id, user):
    """The page's blocks as readers see them, with the key state and status counts for managers."""
    context = StatusContext(page, project_id)
    html = source_html(page, project_id)
    manager = is_manager(user.id, page, project_id)
    summary = []
    for block in parse_blocks(html):
        item = {
            "block_id": block.id,
            "kind": block.kind,
            "question_count": block.total,
            "pass_mark": block.required_score if block.kind == PageQuizAttempt.QUIZ else None,
            "key_complete": None,
            "current": None,
            "outdated": None,
            "missing": None,
        }
        if manager:
            item["key_complete"] = key_complete(block, current_key(page.id, block.id))
            item.update(status_counts(status_rows(page, project_id, block.id, context)))
        summary.append(item)
    return summary
