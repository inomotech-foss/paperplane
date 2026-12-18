/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import useSWR from "swr";
// services
import { IssueLockService } from "@/services/issue/issue_lock.service";
import type { TWorkItemLock } from "@/services/issue/issue_lock.service";

const lockService = new IssueLockService();

export const workItemLockKey = (issueId: string) => `WORK_ITEM_LOCK_${issueId}`;

/**
 * The lock that holds a work item, if any. `isLockedForMe` is true when someone else holds
 * it: the work item is then read-only for the viewer (the API refuses writes with 423).
 */
export const useWorkItemLock = (workspaceSlug: string | undefined, projectId: string | undefined, issueId: string) => {
  const { data, error, mutate } = useSWR<TWorkItemLock | null, Error>(
    workspaceSlug && projectId && issueId ? workItemLockKey(issueId) : null,
    () => lockService.getLock(workspaceSlug ?? "", projectId ?? "", issueId),
    { revalidateOnFocus: true }
  );
  const lock = data ?? null;
  return {
    lock,
    isLockedForMe: !!lock && !lock.can_edit,
    /**
     * Whether the lock is known. Editors cannot switch from editable to read-only after
     * they mount, so views wait for this before rendering them.
     */
    isLoaded: data !== undefined || error !== undefined,
    unlock: async (reason?: string) => {
      await lockService.unlock(workspaceSlug ?? "", projectId ?? "", lock?.issue_id ?? issueId, reason);
      await mutate(null, { revalidate: true });
    },
  };
};
