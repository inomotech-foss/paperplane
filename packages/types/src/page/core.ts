/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { TLogoProps } from "../client-json";
import type { EPageAccess } from "../enums";
import type { TPageExtended } from "./extended";

export type TPage = {
  access: EPageAccess | undefined;
  archived_at: string | null | undefined;
  color: string | undefined;
  created_at: string | undefined;
  created_by: string | null | undefined;
  description_json?: object;
  description_html?: string;
  id: string | undefined;
  is_favorite: boolean;
  is_locked: boolean;
  /** The bot user that generates the page; it is read-only for everyone else. */
  managed_by?: string | null;
  /** When the page was taken as a snapshot; a snapshot can never be changed. */
  frozen_at?: string | null;
  label_ids: string[] | undefined;
  name: string | undefined;
  owned_by: string | undefined;
  parent: string | null | undefined;
  sort_order: number;
  project_ids?: string[] | undefined;
  updated_at: string | undefined;
  updated_by: string | null | undefined;
  workspace: string | undefined;
  logo_props: TLogoProps | undefined;
} & TPageExtended;

// page filters
export type TPageNavigationTabs = "public" | "private" | "archived";

export type TPageFiltersSortKey = "sort_order" | "name" | "created_at" | "updated_at" | "opened_at";

export type TPageFiltersSortBy = "asc" | "desc";

export type TPageFilterProps = {
  created_at?: string[] | null;
  created_by?: string[] | null;
  favorites?: boolean;
  labels?: string[] | null;
};

export type TPageFilters = {
  searchQuery: string;
  sortKey: TPageFiltersSortKey;
  sortBy: TPageFiltersSortBy;
  filters?: TPageFilterProps;
};

export type TPageEmbedType = "mention" | "issue";

/** Document control fields of a page, see apps/api/plane/utils/page_metadata.py. */
export type TPageClassification = "public" | "internal" | "confidential" | "strictly_confidential";

export type TPageOwnerKind = "member" | "page" | "text";

/** A page's owner and classification, resolved for display by the API. */
export type TPageMetadataDisplay = {
  owner: {
    kind: TPageOwnerKind;
    id: string | null;
    text: string;
    name: string;
    is_resolved: boolean;
  } | null;
  classification: { code: TPageClassification; label: string } | null;
};

export type TPageVersion = {
  created_at: string;
  created_by: string | null;
  description_binary?: string | null;
  description_html?: string | null;
  description_json?: object;
  id: string;
  last_saved_at: string;
  /** Owner and classification as they were in this version (version details only). */
  metadata_display?: TPageMetadataDisplay;
  owned_by: string;
  page: string;
  updated_at: string;
  updated_by: string | null;
  workspace: string;
};

export type TDocumentPayload = {
  description_binary: string;
  description_html: string;
  description_json: object;
  /** The generation of the document the binary was taken from. The API refuses a save of an older one. */
  description_generation?: number;
};

/** A page's stored Yjs document and the generation it belongs to (null when the API does not send one). */
export type TStoredPageDescription = {
  binary: ArrayBuffer;
  generation: number | null;
};

export type TWebhookConnectionQueryParams = {
  documentType: "project_page" | "team_page" | "workspace_page";
  projectId?: string;
  teamId?: string;
  workspaceSlug: string;
};
