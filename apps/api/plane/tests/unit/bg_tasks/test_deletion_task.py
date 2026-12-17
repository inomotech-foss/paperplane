# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import pytest
from django.conf import settings
from django.utils import timezone

from plane.bgtasks.deletion_task import hard_delete, restore_related_objects, soft_delete_related_objects
from plane.db.models import (
    DeployBoard,
    Intake,
    Issue,
    IssueActivity,
    IssueComment,
    IssueType,
    Page,
    PageApproval,
    PageApprovalEvent,
    PageVersion,
    Project,
    ProjectMember,
    ProjectPage,
    ServiceDeskConfig,
    Workspace,
)
from plane.utils import page_approval
from plane.utils.issue_type import link_starter_type


def long_ago():
    return timezone.now() - timezone.timedelta(days=settings.HARD_DELETE_AFTER_DAYS + 1)


def typed_project(workspace, identifier):
    project = Project.objects.create(name=identifier, identifier=identifier, workspace=workspace)
    task = link_starter_type(project)
    Issue.objects.create(name="Live", workspace=workspace, project=project, type=task)
    Issue.objects.create(name="Deleted", workspace=workspace, project=project, type=task, deleted_at=timezone.now())
    publish_intake_form(project, task)
    ServiceDeskConfig.objects.create(
        project=project, mailbox_email="desk@example.com", is_enabled=True, issue_type=task
    )
    return project, task


def publish_intake_form(project, issue_type):
    intake = Intake.objects.create(name="Intake", workspace=project.workspace, project=project)
    return DeployBoard.objects.create(
        entity_name="project",
        entity_identifier=project.id,
        project=project,
        intake=intake,
        intake_issue_type=issue_type,
    )


@pytest.mark.unit
@pytest.mark.django_db
def test_soft_deleting_a_type_leaves_its_work_items_alone(workspace):
    project = Project.objects.create(name="Ops", identifier="OPS", workspace=workspace)
    issue_type = IssueType.objects.create(workspace=workspace, name="Spike")
    issue = Issue.objects.create(name="Item", workspace=workspace, project=project, type=issue_type)
    board = publish_intake_form(project, issue_type)
    desk = ServiceDeskConfig.objects.create(project=project, mailbox_email="desk@example.com", issue_type=issue_type)
    IssueType.objects.filter(pk=issue_type.pk).update(deleted_at=timezone.now())

    soft_delete_related_objects("db", "issuetype", issue_type.pk)

    issue = Issue.all_objects.get(pk=issue.pk)
    assert (issue.type_id, issue.deleted_at) == (issue_type.id, None)
    assert DeployBoard.all_objects.get(pk=board.pk).deleted_at is None
    assert ServiceDeskConfig.all_objects.get(pk=desk.pk).deleted_at is None


@pytest.mark.unit
@pytest.mark.django_db
def test_the_nightly_purge_removes_a_deleted_workspace_with_typed_work_items(create_user):
    workspace = Workspace.objects.create(name="Gone", slug="gone", owner=create_user)
    project, task = typed_project(workspace, "GONE")
    Workspace.objects.filter(pk=workspace.pk).update(deleted_at=long_ago())

    hard_delete()

    assert not Workspace.all_objects.filter(pk=workspace.pk).exists()
    assert not Issue.all_objects.filter(project_id=project.id).exists()
    assert not DeployBoard.all_objects.filter(project_id=project.id).exists()
    assert not ServiceDeskConfig.all_objects.filter(project_id=project.id).exists()
    assert not IssueType.all_objects.filter(pk=task.pk).exists()


@pytest.mark.unit
@pytest.mark.django_db
def test_the_nightly_purge_removes_a_deleted_project_and_keeps_its_types(workspace):
    project, task = typed_project(workspace, "OLD")
    kept, _ = typed_project(workspace, "KEPT")
    Project.objects.filter(pk=project.pk).update(deleted_at=long_ago())

    hard_delete()

    assert not Project.all_objects.filter(pk=project.pk).exists()
    assert not Issue.all_objects.filter(project_id=project.id).exists()
    assert not DeployBoard.all_objects.filter(project_id=project.id).exists()
    assert not ServiceDeskConfig.all_objects.filter(project_id=project.id).exists()
    assert IssueType.objects.filter(pk=task.pk).exists()
    assert Issue.objects.filter(project=kept).count() == 1


@pytest.mark.unit
@pytest.mark.django_db
def test_hard_delete_removes_issues_with_activities_and_detaches_live_sub_items(workspace):
    project = Project.objects.create(name="Old", identifier="OLD", workspace=workspace)
    task = link_starter_type(project)
    issue = Issue.objects.create(name="Gone", workspace=workspace, project=project, type=task)
    deleted_child = Issue.objects.create(name="Gone too", workspace=workspace, project=project, type=task, parent=issue)
    live_child = Issue.objects.create(name="Kept", workspace=workspace, project=project, type=task, parent=issue)
    comment = IssueComment.objects.create(issue=issue, project=project, comment_html="<p>x</p>")
    for item in (issue, deleted_child):
        IssueActivity.objects.create(issue=item, project=project, workspace=workspace, issue_comment=comment)
    Issue.all_objects.filter(pk__in=[issue.pk, deleted_child.pk]).update(deleted_at=long_ago())

    hard_delete()

    assert not Issue.all_objects.filter(pk__in=[issue.pk, deleted_child.pk]).exists()
    assert Issue.objects.get(pk=live_child.pk).parent_id is None
    assert not IssueActivity.all_objects.exists()


@pytest.mark.unit
@pytest.mark.django_db
def test_hard_delete_purges_issue_trees_across_batches(workspace, monkeypatch):
    monkeypatch.setattr("plane.bgtasks.deletion_task.PURGE_BATCH_SIZE", 1)
    project = Project.objects.create(name="Batch", identifier="BAT", workspace=workspace)
    task = link_starter_type(project)
    parents = [Issue.objects.create(name=f"Parent {n}", workspace=workspace, project=project, type=task) for n in "ab"]
    children = [
        Issue.objects.create(name=f"Child of {p.name}", workspace=workspace, project=project, type=task, parent=p)
        for p in parents
    ]
    for item in parents + children:
        IssueActivity.objects.create(issue=item, project=project, workspace=workspace)
    Issue.all_objects.filter(project=project).update(deleted_at=long_ago())

    hard_delete()

    assert not Issue.all_objects.filter(project=project).exists()
    assert not IssueActivity.all_objects.exists()


@pytest.mark.unit
@pytest.mark.django_db
def test_a_cascade_stamps_rows_with_the_deleted_rows_timestamp(workspace):
    project = Project.objects.create(name="Stamp", identifier="STMP", workspace=workspace)
    task = link_starter_type(project)
    issue = Issue.objects.create(name="Parent", workspace=workspace, project=project, type=task)
    child = Issue.objects.create(name="Child", workspace=workspace, project=project, type=task, parent=issue)
    comment = IssueComment.objects.create(issue=child, project=project, comment_html="<p>x</p>")
    Issue.all_objects.filter(pk=issue.pk).update(deleted_at=long_ago())

    soft_delete_related_objects("db", "issue", issue.pk)

    stamp = Issue.all_objects.get(pk=issue.pk).deleted_at
    assert Issue.all_objects.get(pk=child.pk).deleted_at == stamp
    assert IssueComment.all_objects.get(pk=comment.pk).deleted_at == stamp


def approval_page(workspace, user, identifier="DOCS"):
    project = Project.objects.create(
        name=identifier, identifier=identifier, workspace=workspace, is_page_approval_enabled=True
    )
    page = Page.objects.create(name="Policy", workspace=workspace, owned_by=user, description_html="<p>v1</p>")
    ProjectPage.objects.create(workspace=workspace, project=project, page=page)
    ProjectMember.objects.create(workspace=workspace, project=project, member=user, role=20)
    page_approval.submit(page, project.id, user)
    page_approval.set_review_date(page, project.id, user, timezone.now().date())
    return project, page


@pytest.mark.unit
@pytest.mark.django_db
def test_a_page_soft_delete_cascades_to_its_approval_events_and_everything_else(workspace, create_user):
    project, page = approval_page(workspace, create_user)
    events = list(PageApprovalEvent.objects.filter(page=page).values_list("pk", flat=True))
    content = PageApprovalEvent.objects.filter(page=page).values("action", "comment", "version_id", "actor_id")
    before = list(content)
    assert len(events) == 2
    Page.all_objects.filter(pk=page.pk).update(deleted_at=long_ago())

    soft_delete_related_objects("db", "page", page.pk)

    stamp = Page.all_objects.get(pk=page.pk).deleted_at
    assert PageApproval.all_objects.get(page=page).deleted_at == stamp
    assert set(PageVersion.all_objects.filter(page=page).values_list("deleted_at", flat=True)) == {stamp}
    assert ProjectPage.all_objects.get(page=page).deleted_at == stamp
    assert set(PageApprovalEvent.all_objects.filter(pk__in=events).values_list("deleted_at", flat=True)) == {stamp}
    # only the soft delete marker changed
    assert list(PageApprovalEvent.all_objects.filter(pk__in=events).values(*before[0])) == before


@pytest.mark.unit
@pytest.mark.django_db
def test_approval_events_come_back_when_their_page_is_restored(workspace, create_user):
    project, page = approval_page(workspace, create_user)
    Page.all_objects.filter(pk=page.pk).update(deleted_at=timezone.now())
    soft_delete_related_objects("db", "page", page.pk)
    since = Page.all_objects.get(pk=page.pk).deleted_at
    Page.all_objects.filter(pk=page.pk).update(deleted_at=None)

    restore_related_objects(Page, [page.pk], since)

    assert PageApprovalEvent.objects.filter(page=page).count() == 2
    assert PageApproval.objects.filter(page=page).exists()


@pytest.mark.unit
@pytest.mark.django_db
def test_a_project_soft_delete_cascades_to_its_approval_events(workspace, create_user):
    project, page = approval_page(workspace, create_user)
    Project.all_objects.filter(pk=project.pk).update(deleted_at=timezone.now())

    soft_delete_related_objects("db", "project", project.pk)

    assert not PageApprovalEvent.objects.filter(project=project).exists()
    assert PageApprovalEvent.all_objects.filter(project=project).count() == 2


@pytest.mark.unit
@pytest.mark.django_db
def test_the_nightly_purge_removes_a_deleted_pages_approval_events(workspace, create_user):
    project, page = approval_page(workspace, create_user)
    Page.all_objects.filter(pk=page.pk).update(deleted_at=long_ago())
    soft_delete_related_objects("db", "page", page.pk)

    hard_delete()

    assert not Page.all_objects.filter(pk=page.pk).exists()
    assert not PageApprovalEvent.all_objects.filter(page_id=page.pk).exists()
    assert not PageApproval.all_objects.filter(page_id=page.pk).exists()


@pytest.mark.unit
@pytest.mark.django_db
def test_a_relation_that_cannot_cascade_is_logged_and_the_others_still_do(workspace, create_user, monkeypatch, caplog):
    project, page = approval_page(workspace, create_user)

    def refuse(self, *args, **kwargs):
        raise ValueError("refused")

    monkeypatch.setattr(PageApproval, "save", refuse)
    Page.all_objects.filter(pk=page.pk).update(deleted_at=timezone.now())

    with caplog.at_level("ERROR", logger="plane.worker"):
        soft_delete_related_objects("db", "page", page.pk)

    assert PageApproval.all_objects.get(page=page).deleted_at is None
    assert not PageApprovalEvent.objects.filter(page=page).exists()
    assert not PageVersion.objects.filter(page=page).exists()
    [record] = [r for r in caplog.records if r.name == "plane.worker"]
    assert "could not cascade to approval" in record.getMessage()
    assert record.exc_info is not None
