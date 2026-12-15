# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import pytest
from crum import impersonate
from django.utils import timezone

from plane.db.models import Page, PageApprovalEvent, Project, User

pytestmark = [pytest.mark.unit, pytest.mark.django_db]


@pytest.fixture
def event(workspace, create_user):
    project = Project.objects.create(name="Docs", identifier="DOCS", workspace=workspace)
    page = Page.objects.create(name="Policy", workspace=workspace, owned_by=create_user)
    return PageApprovalEvent.objects.create(
        workspace=workspace, project=project, page=page, action=PageApprovalEvent.SUBMITTED, actor=create_user
    )


def stored(event):
    return PageApprovalEvent.all_objects.get(pk=event.pk)


def test_the_soft_delete_marker_can_be_set_and_cleared(event):
    other = User.objects.create(email="other@plane.so", username="other")
    stamp = timezone.now()

    event.deleted_at = stamp
    with impersonate(other):
        event.save()

    assert (stored(event).deleted_at, stored(event).updated_by_id) == (stamp, other.id)
    event.deleted_at = None
    event.save()
    assert stored(event).deleted_at is None


@pytest.mark.parametrize(
    "field, value",
    [("comment", "rewritten"), ("action", PageApprovalEvent.APPROVED), ("actor_id", None), ("revision", 7)],
)
def test_content_cannot_be_changed(event, field, value):
    setattr(event, field, value)
    with pytest.raises(ValueError, match="cannot be changed"):
        event.save()


def test_content_cannot_be_changed_together_with_a_soft_delete(event):
    event.deleted_at = timezone.now()
    event.comment = "rewritten"

    with pytest.raises(ValueError, match="cannot be changed"):
        event.save()

    assert (stored(event).deleted_at, stored(event).comment) == (None, "")


def test_a_row_that_is_gone_cannot_be_saved_again(event):
    PageApprovalEvent.all_objects.filter(pk=event.pk).delete()

    with pytest.raises(ValueError, match="cannot be changed"):
        event.save()


def test_rows_cannot_be_deleted_one_by_one(event):
    with pytest.raises(ValueError, match="cannot be deleted"):
        event.delete()
    with pytest.raises(ValueError, match="cannot be deleted"):
        event.delete(soft=False)

    assert stored(event).deleted_at is None
