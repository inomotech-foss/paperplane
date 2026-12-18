# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from .project import (
    ProjectListCreateAPIEndpoint,
    ProjectListLiteAPIEndpoint,
    ProjectDetailAPIEndpoint,
    ProjectArchiveUnarchiveAPIEndpoint,
    ProjectSummaryAPIEndpoint,
)

from .state import (
    StateListCreateAPIEndpoint,
    StateDetailAPIEndpoint,
)

from .issue import (
    WorkspaceIssueAPIEndpoint,
    IssueListCreateAPIEndpoint,
    IssueDetailAPIEndpoint,
    LabelListCreateAPIEndpoint,
    LabelDetailAPIEndpoint,
    IssueLinkListCreateAPIEndpoint,
    IssueLinkDetailAPIEndpoint,
    IssueCommentListCreateAPIEndpoint,
    IssueCommentDetailAPIEndpoint,
    IssueActivityListAPIEndpoint,
    IssueActivityDetailAPIEndpoint,
    IssueAttachmentListCreateAPIEndpoint,
    IssueAttachmentContentAPIEndpoint,
    IssueAttachmentDetailAPIEndpoint,
    IssueSearchEndpoint,
    IssueRelationListCreateAPIEndpoint,
    IssueRelationRemoveAPIEndpoint,
)

from .cycle import (
    CycleListCreateAPIEndpoint,
    CycleListLiteAPIEndpoint,
    CycleDetailAPIEndpoint,
    CycleIssueListCreateAPIEndpoint,
    CycleIssueDetailAPIEndpoint,
    TransferCycleIssueAPIEndpoint,
    CycleArchiveUnarchiveAPIEndpoint,
)

from .module import (
    ModuleListCreateAPIEndpoint,
    ModuleListLiteAPIEndpoint,
    ModuleDetailAPIEndpoint,
    ModuleIssueListCreateAPIEndpoint,
    ModuleIssueDetailAPIEndpoint,
    ModuleArchiveUnarchiveAPIEndpoint,
)

from .member import (
    ProjectMemberListCreateAPIEndpoint,
    ProjectMemberDetailAPIEndpoint,
    ProjectMemberLiteAPIEndpoint,
    WorkspaceMemberAPIEndpoint,
    WorkspaceMemberLiteAPIEndpoint,
)

from .intake import (
    IntakeIssueListCreateAPIEndpoint,
    IntakeIssueDetailAPIEndpoint,
)

from .asset import UserAssetEndpoint, UserServerAssetEndpoint, GenericAssetEndpoint

from .user import UserEndpoint

from .invite import WorkspaceInvitationsViewset

from .page import PageListCreateAPIEndpoint, PageDetailAPIEndpoint, PageSnapshotAPIEndpoint
from .page_comment import (
    PageCommentListCreateAPIEndpoint,
    PageCommentDetailAPIEndpoint,
    PageCommentResolveAPIEndpoint,
)
from .page_approval import (
    PageApprovalAPIEndpoint,
    PageApprovalEventsAPIEndpoint,
    PageApprovalRegisterAPIEndpoint,
    PageApprovalReviewDateAPIEndpoint,
    PageApprovalSubmitAPIEndpoint,
)
from .page_quiz import (
    PageQuizAttemptsAPIEndpoint,
    PageQuizKeyAPIEndpoint,
    PageQuizListAPIEndpoint,
    PageQuizStatusAPIEndpoint,
    ProjectQuizAttemptsAPIEndpoint,
)
from .page_version import (
    PageVersionListCreateAPIEndpoint,
    PageVersionDetailAPIEndpoint,
)

from .sticky import StickyViewSet

from .work_item_sequence import (
    ProjectWorkItemSequenceAPIEndpoint,
    WorkItemNumberReleaseAPIEndpoint,
    WorkItemRenumberAPIEndpoint,
)
from .work_item_archive import (
    WorkItemArchiveAPIEndpoint,
    WorkItemArchiveListAPIEndpoint,
    WorkItemUnarchiveAPIEndpoint,
)
from .work_item_trash import DeletedWorkItemListAPIEndpoint, DeletedWorkItemRestoreAPIEndpoint

from .work_item_workspace import (
    WorkspaceWorkItemCountAPIEndpoint,
    WorkspaceWorkItemListAPIEndpoint,
)

from .project_feature import ProjectFeatureAPIEndpoint

from .issue_property import (
    IssuePropertyListCreateAPIEndpoint,
    IssuePropertyDetailAPIEndpoint,
    IssuePropertyOptionListCreateAPIEndpoint,
    IssuePropertyOptionDetailAPIEndpoint,
    IssuePropertySingleValueAPIEndpoint,
    IssuePropertyValueAPIEndpoint,
)

from .issue_type import (
    IssueTypeImportAPIEndpoint,
    IssueTypeMigrateAPIEndpoint,
    WorkspaceIssueTypeMigrateAPIEndpoint,
    IssueTypeListCreateAPIEndpoint,
    IssueTypeDetailAPIEndpoint,
    WorkspaceIssueTypeListCreateAPIEndpoint,
    WorkspaceIssueTypeDetailAPIEndpoint,
)

from .issue_lock import WorkItemLockAPIEndpoint
