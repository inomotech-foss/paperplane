/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { observer } from "mobx-react";
import { Lock, LockOpen } from "lucide-react";
// hooks
import { useIssueDetail } from "@/hooks/store/use-issue-detail";
// components
import { IssueActivityBlockComponent } from "./";

type TIssueLockActivity = { activityId: string; ends: "top" | "bottom" | undefined };

/** A work item was locked or unlocked; the text, with the reason, comes from the API. */
export const IssueLockActivity = observer(function IssueLockActivity(props: TIssueLockActivity) {
  const { activityId, ends } = props;
  const {
    activity: { getActivityById },
  } = useIssueDetail();

  const activity = getActivityById(activityId);
  if (!activity) return <></>;
  const Icon = activity.verb === "unlocked" ? LockOpen : Lock;

  return (
    <IssueActivityBlockComponent
      icon={<Icon className="h-3.5 w-3.5 text-secondary" aria-hidden="true" />}
      activityId={activityId}
      ends={ends}
    >
      {activity.comment}.
    </IssueActivityBlockComponent>
  );
});
