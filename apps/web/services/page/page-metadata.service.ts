/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { ApiSchema } from "@plane/api-types";
import { unwrap } from "@plane/services";
import { apiClient } from "@/services/api-client";

export type TPageMetadata = ApiSchema<"PageMetadata">;
export type TPageMetadataUpdate = ApiSchema<"PatchedPageMetadataUpdateRequest">;

const pagePath = (slug: string, project_id: string, page_id: string) => ({ path: { slug, project_id, page_id } });

/**
 * A page's document control fields: owner and classification.
 * They are part of the page's content, so a change shows as an unapproved change.
 */
export class PageMetadataService {
  async get(workspaceSlug: string, projectId: string, pageId: string): Promise<TPageMetadata> {
    return unwrap(
      apiClient.GET("/api/workspaces/{slug}/projects/{project_id}/pages/{page_id}/metadata/", {
        params: pagePath(workspaceSlug, projectId, pageId),
      })
    );
  }

  async update(
    workspaceSlug: string,
    projectId: string,
    pageId: string,
    data: TPageMetadataUpdate
  ): Promise<TPageMetadata> {
    return unwrap(
      apiClient.PATCH("/api/workspaces/{slug}/projects/{project_id}/pages/{page_id}/metadata/", {
        params: pagePath(workspaceSlug, projectId, pageId),
        body: data,
      })
    );
  }
}
