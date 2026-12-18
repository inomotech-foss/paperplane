/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { ApiSchema } from "@plane/api-types";
import { ApiError, unwrap } from "@plane/services";
import { apiClient } from "@/services/api-client";

/** The lock that holds a work item: who holds it, why, and what the viewer may do. */
export type TWorkItemLock = ApiSchema<"WorkItemLock">;

const lockPath = (slug: string, project_id: string, issue_id: string) => ({ path: { slug, project_id, issue_id } });

/** Errors are thrown as `ApiError` from `@plane/services`. */
export class IssueLockService {
  /** The lock holding the work item (its own or an ancestor's), or null when it is not locked. */
  async getLock(workspaceSlug: string, projectId: string, issueId: string): Promise<TWorkItemLock | null> {
    try {
      return await unwrap(
        apiClient.GET("/api/workspaces/{slug}/projects/{project_id}/issues/{issue_id}/lock/", {
          params: lockPath(workspaceSlug, projectId, issueId),
        })
      );
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) return null;
      throw error;
    }
  }

  async unlock(workspaceSlug: string, projectId: string, issueId: string, reason?: string): Promise<void> {
    await unwrap(
      apiClient.DELETE("/api/workspaces/{slug}/projects/{project_id}/issues/{issue_id}/lock/", {
        params: { ...lockPath(workspaceSlug, projectId, issueId), query: reason ? { reason } : {} },
      })
    );
  }
}
