/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { TPageClassification, TPageMetadataDisplay } from "@plane/types";
import type { TPageApprovalStatus } from "@/services/page";

type TBadgeVariant = "neutral" | "brand" | "success" | "danger" | "warning";

/** The levels in order, as the API names them. */
export const CLASSIFICATION_OPTIONS: { value: TPageClassification; label: string }[] = [
  { value: "public", label: "Public" },
  { value: "internal", label: "Internal" },
  { value: "confidential", label: "Confidential" },
  { value: "strictly_confidential", label: "Strictly confidential" },
];

const CLASSIFICATION_VARIANT: Record<TPageClassification, TBadgeVariant> = {
  public: "neutral",
  internal: "brand",
  confidential: "warning",
  strictly_confidential: "danger",
};

export const classificationVariant = (code: TPageClassification): TBadgeVariant => CLASSIFICATION_VARIANT[code];

/**
 * Whether a page shows the metadata widget: always in projects with page approvals (where owner
 * and classification are controlled content), elsewhere only once something is set.
 */
export const showsMetadataWidget = (
  approvalsEnabled: boolean,
  metadata: Pick<TPageMetadataDisplay, "owner" | "classification"> | undefined
): boolean => approvalsEnabled || !!(metadata?.owner || metadata?.classification);

type TApprovalFields = Pick<
  TPageApprovalStatus,
  "in_force_kind" | "approved_at" | "approved_by" | "legacy_note" | "revision"
>;

/**
 * The "Approved" line: who approved the version in force and when, or, for a baseline, what the
 * page recorded before it came here. A baseline is never called approved.
 */
export const approvalLine = (
  status: TApprovalFields | undefined,
  approverName: string | undefined,
  formatDate: (value: string) => string | undefined
): string => {
  if (!status?.in_force_kind) return "Not approved yet";
  if (status.in_force_kind === "baseline") return status.legacy_note || "Baseline, not reviewed in Paperplane";
  const parts = [`Rev ${status.revision}`];
  if (status.approved_at) parts.push(formatDate(status.approved_at) ?? "");
  if (approverName) parts.push(`by ${approverName}`);
  return parts.filter(Boolean).join(", ");
};

/** The URL of a page that owns another, e.g. a role page. */
export const ownerPageUrl = (workspaceSlug: string, projectId: string, pageId: string) =>
  `/${workspaceSlug}/projects/${projectId}/pages/${pageId}/`;
