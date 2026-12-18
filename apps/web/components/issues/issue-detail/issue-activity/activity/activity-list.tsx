/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { observer } from "mobx-react";
// helpers
import { getValidKeysFromObject } from "@plane/utils";
// hooks
import { useIssueDetail } from "@/hooks/store/use-issue-detail";
import { useTimeLineRelationOptions } from "@/components/relations";
// local components
import { IssueArchivedAtActivity } from "./actions/archived-at";
import { IssueAssigneeActivity } from "./actions/assignee";
import { IssueAttachmentActivity } from "./actions/attachment";
import { IssueCycleActivity } from "./actions/cycle";
import { IssueDefaultActivity } from "./actions/default";
import { IssueDescriptionActivity } from "./actions/description";
import { IssueEstimateActivity } from "./actions/estimate";
import { IssueInboxActivity } from "./actions/inbox";
import { IssueLabelActivity } from "./actions/label";
import { IssueLinkActivity } from "./actions/link";
import { IssueModuleActivity } from "./actions/module";
import { IssueNameActivity } from "./actions/name";
import { IssueParentActivity } from "./actions/parent";
import { IssuePriorityActivity } from "./actions/priority";
import { IssuePropertyActivity } from "./actions/property";
import { IssueLockActivity } from "./actions/lock";
import { IssueRelationActivity } from "./actions/relation";
import { IssueStartDateActivity } from "./actions/start_date";
import { IssueStateActivity } from "./actions/state";
import { IssueTargetDateActivity } from "./actions/target_date";
import { IssueTypeActivity } from "./actions/type";

type TIssueActivityItem = {
  activityId: string;
  ends: "top" | "bottom" | undefined;
};

export const IssueActivityItem = observer(function IssueActivityItem(props: TIssueActivityItem) {
  const { activityId, ends } = props;
  // hooks
  const {
    activity: { getActivityById },
    // oxlint-disable-next-line no-empty-pattern
    comment: {},
  } = useIssueDetail();
  const ISSUE_RELATION_OPTIONS = useTimeLineRelationOptions();
  const activityRelations = getValidKeysFromObject(ISSUE_RELATION_OPTIONS);

  const componentDefaultProps = { activityId, ends };

  const activityField = getActivityById(activityId)?.field;
  switch (activityField) {
    case null: // default issue creation
    case "issue":
      return <IssueDefaultActivity {...componentDefaultProps} />;
    case "state":
      return <IssueStateActivity {...componentDefaultProps} showIssue={false} />;
    case "name":
      return <IssueNameActivity {...componentDefaultProps} />;
    case "description":
      return <IssueDescriptionActivity {...componentDefaultProps} showIssue={false} />;
    case "assignees":
      return <IssueAssigneeActivity {...componentDefaultProps} showIssue={false} />;
    case "priority":
      return <IssuePriorityActivity {...componentDefaultProps} showIssue={false} />;
    case "estimate_points":
    case "estimate_categories":
    case "estimate_point" /* This case is to handle all the older recorded activities for estimates. Field changed from  "estimate_point" -> `estimate_${estimate_type}`*/:
      return <IssueEstimateActivity {...componentDefaultProps} showIssue={false} />;
    case "parent":
      return <IssueParentActivity {...componentDefaultProps} showIssue={false} />;
    case activityRelations.find((field) => field === activityField):
      return <IssueRelationActivity {...componentDefaultProps} />;
    case "start_date":
      return <IssueStartDateActivity {...componentDefaultProps} showIssue={false} />;
    case "target_date":
      return <IssueTargetDateActivity {...componentDefaultProps} showIssue={false} />;
    case "cycles":
      return <IssueCycleActivity {...componentDefaultProps} />;
    case "modules":
      return <IssueModuleActivity {...componentDefaultProps} />;
    case "labels":
      return <IssueLabelActivity {...componentDefaultProps} showIssue={false} />;
    case "link":
      return <IssueLinkActivity {...componentDefaultProps} showIssue={false} />;
    case "attachment":
      return <IssueAttachmentActivity {...componentDefaultProps} showIssue={false} />;
    case "archived_at":
      return <IssueArchivedAtActivity {...componentDefaultProps} />;
    case "intake":
    case "inbox":
      return <IssueInboxActivity {...componentDefaultProps} />;
    case "type":
      return <IssueTypeActivity {...componentDefaultProps} showIssue={false} />;
    case "property":
      return <IssuePropertyActivity {...componentDefaultProps} />;
    case "lock":
      return <IssueLockActivity {...componentDefaultProps} />;
    default:
      return null;
  }
});
