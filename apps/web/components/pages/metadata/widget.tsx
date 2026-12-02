/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import type { ReactNode } from "react";
import { observer } from "mobx-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import useSWR from "swr";
// plane imports
import { Badge } from "@makeplane/propel/components/badge";
import { Select } from "@plane/blocks/select";
import { setToast } from "@plane/blocks/toast";
import { ApiError } from "@plane/services";
import type { TPageClassification, TPageMetadataDisplay } from "@plane/types";
import { cn, renderFormattedDate } from "@plane/utils";
// hooks
import { useMember } from "@/hooks/store/use-member";
import { useProject } from "@/hooks/store/use-project";
// services
import type { TPageMetadataUpdate } from "@/services/page/page-metadata.service";
// store
import type { TPageInstance } from "@/store/pages/base-page";
import { approvalBadge } from "@/store/pages/page-approval";
import {
  approvalLine,
  CLASSIFICATION_OPTIONS,
  classificationVariant,
  ownerPageUrl,
  showsMetadataWidget,
} from "@/store/pages/page-metadata";
// local imports
import { usePageApproval } from "../approval/use-page-approval";
import { PageOwnerDialog } from "./owner-dialog";

type Props = {
  page: TPageInstance;
  /**
   * The metadata of a frozen version (the version in force, or one in the history), shown
   * read-only instead of the page's own.
   */
  versionMetadata?: TPageMetadataDisplay;
  className?: string;
};

type TOption = (typeof CLASSIFICATION_OPTIONS)[number];

const errorMessage = (error: unknown) => (error instanceof ApiError && error.error) || "Please try again.";

function Row(props: { label: string; children: ReactNode }) {
  return (
    <div className="flex min-w-0 items-baseline gap-3 py-1">
      <dt className="w-28 flex-shrink-0 text-12 text-tertiary">{props.label}</dt>
      <dd className="min-w-0 flex-1 truncate text-13 text-primary">{props.children}</dd>
    </div>
  );
}

function classificationBadge(code: TPageClassification, label: string) {
  return <Badge variant={classificationVariant(code)} size="sm" label={label} />;
}

function Empty() {
  return <span className="text-tertiary">Not set</span>;
}

type TOwner = TPageMetadataDisplay["owner"];
type TClassification = TPageMetadataDisplay["classification"];
type TStatus = NonNullable<ReturnType<typeof usePageApproval>["status"]>;
type TUpdate = (data: TPageMetadataUpdate) => Promise<void>;

function OwnerValue(props: { owner: TOwner; slug: string; projectId: string | undefined }) {
  const { owner, slug, projectId } = props;
  if (!owner) return <Empty />;
  if (owner.kind === "page" && owner.id && owner.is_resolved && projectId)
    return (
      <Link className="text-accent-primary hover:underline" href={ownerPageUrl(slug, projectId, owner.id)}>
        {owner.name}
      </Link>
    );
  return <span className={cn({ "text-tertiary": !owner.is_resolved })}>{owner.name}</span>;
}

function ClassificationField(props: { classification: TClassification; canEdit: boolean; update: TUpdate }) {
  const { classification, canEdit, update } = props;
  const current = classification ? classificationBadge(classification.code, classification.label) : <Empty />;
  if (!canEdit) return current;
  const selectedOption = CLASSIFICATION_OPTIONS.find((option) => option.value === classification?.code) ?? null;
  return (
    <Select<TOption>
      getValues={() => CLASSIFICATION_OPTIONS}
      value={selectedOption}
      onChange={(value) => {
        const next = CLASSIFICATION_OPTIONS.find((option) => option.value === value)?.value ?? null;
        if (next !== (classification?.code ?? null)) void update({ classification: next });
      }}
      getOptionValue={(option) => option.value}
      getOptionLabel={(option) => option.label}
      showSearch={false}
      pinSelected={false}
      placeholder="Not set"
    >
      <Select.Trigger variant="select-ghost-md" className="-ml-2 max-w-full">
        {current}
      </Select.Trigger>
    </Select>
  );
}

function NextReview({ status }: { status: TStatus }) {
  if (!status.next_review_date) return <Empty />;
  return (
    <span className={cn({ "text-danger-primary": status.is_review_overdue })}>
      {renderFormattedDate(status.next_review_date)}
      {status.is_review_overdue ? " (overdue)" : ""}
    </span>
  );
}

/** Status, approval and next review, from the page's approval record. */
const ApprovalRows = observer(function ApprovalRows(props: { status: TStatus; isVersion: boolean }) {
  const { status, isVersion } = props;
  const { getUserDetails } = useMember();
  const approverName = status.approved_by ? getUserDetails(status.approved_by)?.display_name : undefined;
  const line = approvalLine(status, approverName, renderFormattedDate);
  const badge = approvalBadge(status);
  const showUnapproved = !isVersion && status.has_unapproved_changes && !!status.in_force_version;
  return (
    <>
      <Row label="Status">
        <span className="flex items-center gap-2">
          <Badge variant={badge.variant} size="sm" label={badge.label} />
          {showUnapproved && <span className="text-12 text-tertiary">Unapproved changes</span>}
        </span>
      </Row>
      <Row label={status.in_force_kind === "baseline" ? "Before" : "Approved"}>
        <span title={line}>{line}</span>
      </Row>
      <Row label="Next review">
        <NextReview status={status} />
      </Row>
    </>
  );
});

function OwnerRow(props: {
  owner: TOwner;
  slug: string;
  projectId: string | undefined;
  pageId: string;
  canEdit: boolean;
  update: TUpdate;
}) {
  const { owner, slug, projectId, pageId, canEdit, update } = props;
  const [isOpen, setIsOpen] = useState(false);
  const editable = canEdit && !!projectId;
  return (
    <Row label="Owner">
      <span className="flex min-w-0 items-center gap-2">
        <span className="truncate">
          <OwnerValue owner={owner} slug={slug} projectId={projectId} />
        </span>
        {editable && (
          <button
            type="button"
            className="flex-shrink-0 text-12 text-tertiary hover:text-primary"
            onClick={() => setIsOpen(true)}
          >
            {owner ? "Change" : "Set"}
          </button>
        )}
      </span>
      {editable && (
        <PageOwnerDialog
          open={isOpen}
          owner={owner}
          workspaceSlug={slug}
          projectId={projectId}
          pageId={pageId}
          onSave={(next) => update({ owner: next })}
          onClose={() => setIsOpen(false)}
        />
      )}
    </Row>
  );
}

/** What the widget shows: the version's metadata when one is given, else the page's own. */
const useWidgetState = (page: TPageInstance, versionMetadata: TPageMetadataDisplay | undefined) => {
  const { getProjectById } = useProject();
  const approval = usePageApproval(page);
  const { workspaceSlug } = useParams();
  const { documentMetadata } = page;
  const isVersion = versionMetadata !== undefined;
  useSWR(page.id && !isVersion ? `PAGE_METADATA_${page.id}` : null, () => documentMetadata.fetch(), {
    revalidateOnFocus: false,
  });
  const projectId = page.project_ids?.[0];
  const project = projectId ? getProjectById(projectId) : undefined;
  const update: TUpdate = async (data) => {
    try {
      await documentMetadata.update(data);
    } catch (error) {
      setToast({ type: "error", title: "Could not change the page metadata.", message: errorMessage(error) });
      throw error;
    }
  };
  return {
    isVersion,
    projectId,
    slug: workspaceSlug?.toString() ?? "",
    approvalsEnabled: !!project?.is_page_approval_enabled,
    metadata: versionMetadata ?? documentMetadata.metadata,
    canEdit: !isVersion && page.isContentEditable,
    status: approval.status?.enabled ? approval.status : undefined,
    update,
  };
};

/**
 * The page's document control fields at the top of the page: owner and classification, which
 * are part of the page and edited here, and the status, approval and next review, which come
 * from the page's approval record.
 */
export const PageMetadataWidget = observer(function PageMetadataWidget(props: Props) {
  const { page, versionMetadata, className } = props;
  const state = useWidgetState(page, versionMetadata);
  const { metadata, status } = state;
  if (!showsMetadataWidget(state.approvalsEnabled, metadata)) return null;

  return (
    <section
      aria-label="Document metadata"
      className={cn("mt-3 rounded-md border border-subtle-1 bg-layer-1/40 px-4 py-2", className)}
    >
      <dl className="grid grid-cols-1 gap-x-8 md:grid-cols-2">
        <OwnerRow
          owner={metadata?.owner ?? null}
          slug={state.slug}
          projectId={state.projectId}
          pageId={page.id ?? ""}
          canEdit={state.canEdit}
          update={state.update}
        />
        <Row label="Classification">
          <ClassificationField
            classification={metadata?.classification ?? null}
            canEdit={state.canEdit}
            update={state.update}
          />
        </Row>
        {status && <ApprovalRows status={status} isVersion={state.isVersion} />}
      </dl>
    </section>
  );
});
