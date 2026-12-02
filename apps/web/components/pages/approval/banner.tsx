/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { observer } from "mobx-react";
import { useRouter } from "next/navigation";
// plane imports
import { Banner } from "@makeplane/propel/components/banner";
import { Button } from "@makeplane/propel/components/button";
import { renderFormattedDate } from "@plane/utils";
// hooks
import { useQueryParams } from "@/hooks/use-query-params";
// services
import type { TPageApprovalStatus } from "@/services/page";
// store
import type { TPageInstance } from "@/store/pages/base-page";
import { isBaselineInForce } from "@/store/pages/page-approval";
// local imports
import { changesSinceInForceParams } from "./changes-link";
import { usePageApproval } from "./use-page-approval";

type Props = {
  page: TPageInstance;
};

type TStatus = TPageApprovalStatus;

const approvedTitle = (status: TStatus, baseline: boolean) => {
  if (baseline) return "Baseline version (migrated, not reviewed in Paperplane)";
  const approvedOn = status.approved_at ? renderFormattedDate(status.approved_at) : undefined;
  return `Approved version (Rev ${status.revision}${approvedOn ? `, approved ${approvedOn}` : ""})`;
};

const draftTitle = (status: TStatus, baseline: boolean) => {
  if (baseline) return "This draft has changes since the baseline. Neither has been reviewed in Paperplane.";
  if (status.in_force_version) return "This draft has changes that are not approved yet.";
  return "This page has not been approved yet.";
};

const rejectionNote = (status: TStatus) =>
  status.status === "rejected" && status.rejection_comment ? `Rejected: ${status.rejection_comment}` : undefined;

type TApproval = ReturnType<typeof usePageApproval>;

const approvedDescription = (status: TStatus, baseline: boolean) => {
  const newerDraft = status.has_unapproved_changes ? "A newer draft is being worked on." : undefined;
  return baseline ? [status.legacy_note, newerDraft].filter(Boolean).join(". ") : newerDraft;
};

/** Opens version history with the draft highlighted against the version in force. */
function ShowChangesButton({ status, baseline }: { status: TStatus; baseline: boolean }) {
  const router = useRouter();
  const { updateQueryParams } = useQueryParams();
  if (!status.in_force_version || !status.has_unapproved_changes) return null;
  return (
    <Button
      variant="secondary"
      size="sm"
      stretch="auto"
      label={baseline ? "Show changes since baseline" : "Show changes since approval"}
      onClick={() => router.push(updateQueryParams({ paramsToAdd: changesSinceInForceParams() }))}
    />
  );
}

type TBannerProps = { approval: TApproval; status: TStatus; baseline: boolean; canEdit: boolean };

function InForceBanner({ approval, status, baseline, canEdit }: TBannerProps) {
  return (
    <Banner
      placement="page"
      variant="info"
      title={approvedTitle(status, baseline)}
      description={approvedDescription(status, baseline)}
      actions={
        canEdit ? (
          <>
            <ShowChangesButton status={status} baseline={baseline} />
            <Button
              variant="secondary"
              size="sm"
              stretch="auto"
              label="Edit draft"
              onClick={() => approval.setViewMode("draft")}
            />
          </>
        ) : undefined
      }
    />
  );
}

function DraftBanner({ approval, status, baseline }: Omit<TBannerProps, "canEdit">) {
  return (
    <Banner
      placement="page"
      variant="warning"
      title={draftTitle(status, baseline)}
      description={rejectionNote(status)}
      actions={
        status.in_force_version ? (
          <>
            <ShowChangesButton status={status} baseline={baseline} />
            <Button
              variant="secondary"
              size="sm"
              stretch="auto"
              label={baseline ? "View baseline" : "View approved version"}
              onClick={() => approval.setViewMode("approved")}
            />
          </>
        ) : undefined
      }
    />
  );
}

/**
 * Says which body is on screen: the version in force, or a draft that is not approved (yet).
 * Editors switch between the two; readers see the version in force. A baseline is in force too,
 * but the banner never calls it approved.
 */
export const PageApprovalBanner = observer(function PageApprovalBanner({ page }: Props) {
  const approval = usePageApproval(page);
  const { status } = approval;
  if (!status?.enabled) return null;

  const canEdit = page.canCurrentUserEditPage;
  const baseline = isBaselineInForce(status);
  if (approval.showsApproved(canEdit)) {
    return <InForceBanner approval={approval} status={status} baseline={baseline} canEdit={canEdit} />;
  }
  if (!status.has_unapproved_changes) return null;
  return <DraftBanner approval={approval} status={status} baseline={baseline} />;
});
