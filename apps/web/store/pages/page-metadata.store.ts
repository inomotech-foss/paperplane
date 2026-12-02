/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { action, makeObservable, observable, runInAction } from "mobx";
// services
import { PageMetadataService } from "@/services/page";
import type { TPageMetadata, TPageMetadataUpdate } from "@/services/page";

const service = new PageMetadataService();

/**
 * A page's owner and classification, as the page widget shows and edits them.
 *
 * Fetched when the page is opened. A change is part of the page's content: `onChanged` lets the
 * page refresh its approval status, which then shows unapproved changes.
 */
export class PageMetadataStore {
  metadata: TPageMetadata | undefined = undefined;
  loadFailed = false;

  constructor(
    private workspaceSlug: string | undefined,
    private projectId: string | undefined,
    private pageId: string | undefined,
    private onChanged?: () => Promise<unknown>
  ) {
    makeObservable(this, {
      metadata: observable.ref,
      loadFailed: observable.ref,
      fetch: action,
      update: action,
    });
  }

  private ids(): [string, string, string] {
    if (!this.workspaceSlug || !this.projectId || !this.pageId) throw new Error("Missing required fields.");
    return [this.workspaceSlug, this.projectId, this.pageId];
  }

  fetch = async () => {
    try {
      const metadata = await service.get(...this.ids());
      runInAction(() => {
        this.metadata = metadata;
        this.loadFailed = false;
      });
      return metadata;
    } catch (error) {
      runInAction(() => {
        this.loadFailed = true;
      });
      throw error;
    }
  };

  update = async (data: TPageMetadataUpdate) => {
    const metadata = await service.update(...this.ids(), data);
    runInAction(() => {
      this.metadata = metadata;
    });
    // the approval status reads owner and classification as content
    await this.onChanged?.().catch(() => undefined);
    return metadata;
  };
}
