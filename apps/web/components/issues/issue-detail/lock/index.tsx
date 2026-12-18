/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { WorkItemLockBanner } from "./lock-banner";
import { useWorkItemLock } from "./use-work-item-lock";

export { useWorkItemLock } from "./use-work-item-lock";

type Props = { workspaceSlug: string; projectId: string; issueId: string };

/** The lock banner of a work item, when it (or an ancestor covering it) is locked. */
export function WorkItemLockNotice(props: Props) {
  const { workspaceSlug, projectId, issueId } = props;
  const { lock, unlock } = useWorkItemLock(workspaceSlug, projectId, issueId);
  if (!lock) return null;
  return <WorkItemLockBanner lock={lock} inherited={lock.issue_id !== issueId} onUnlock={unlock} />;
}
