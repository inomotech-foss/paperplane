/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useMemo, useState } from "react";
import { observer } from "mobx-react";
// plane imports
import { useTranslation } from "@plane/i18n";
import { setToast } from "@plane/blocks/toast";
import type { TIssue, TIssueCustomProperty, TIssueCustomPropertyValue, TSubIssueOperations } from "@plane/types";
import { EIssuesStoreType } from "@plane/types";
import { cn, generateWorkItemLink } from "@plane/utils";
// components
import { CustomPropertyIcon } from "@/components/issues/issue-detail/custom-properties/property-icon";
import { formatTableDecimal } from "@/components/issues/issue-detail/custom-properties/table-math";
import { CustomPropertyValueEditor } from "@/components/issues/issue-detail/custom-properties/value-editor";
import { IssueIdentifier } from "@/components/issues/issue-detail/issue-identifier";
// hooks
import { useIssueCustomProperties } from "@/hooks/store/use-issue-custom-properties";
import { useIssueDetail } from "@/hooks/store/use-issue-detail";
import { useIssues } from "@/hooks/store/use-issues";
import { useProject } from "@/hooks/store/use-project";
import useIssuePeekOverviewRedirection from "@/hooks/use-issue-peek-overview-redirection";
import { usePlatformOS } from "@/hooks/use-platform-os";
// local imports
import { getSummedColumnIds, sumNumbers } from "./columns";

type Props = {
  workspaceSlug: string;
  projectId: string;
  parentIssueId: string;
  /** The rows, in their order. */
  workItems: TIssue[];
  /** The fields shown as columns. */
  columns: TIssueCustomProperty[];
  canEdit: boolean;
  subIssueOperations: TSubIssueOperations;
};

const cellClassName = "h-10 border-b-[0.5px] border-subtle px-1.5 align-middle";

/** One work item as a row: its identifier and name, then one editable cell per field. */
const SubWorkItemRow = observer(function SubWorkItemRow(props: {
  workspaceSlug: string;
  workItem: TIssue;
  columns: TIssueCustomProperty[];
  canEdit: boolean;
}) {
  const { workspaceSlug, workItem, columns, canEdit } = props;
  const { t } = useTranslation();
  const { getIssueValue, updateIssueValues } = useIssueCustomProperties();
  const { getProjectById } = useProject();
  const { handleRedirection } = useIssuePeekOverviewRedirection();
  const { isMobile } = usePlatformOS();
  const project = workItem.project_id ? getProjectById(workItem.project_id) : undefined;
  const projectId = workItem.project_id ?? "";

  const handleChange = async (property: TIssueCustomProperty, value: TIssueCustomPropertyValue) => {
    try {
      await updateIssueValues(workspaceSlug, projectId, workItem.id, { [property.id]: value });
    } catch {
      setToast({
        type: "error",
        title: t("common.error.label"),
        message: t("work_item_custom_properties.update_error"),
      });
    }
  };

  const link = generateWorkItemLink({
    workspaceSlug,
    projectId: workItem.project_id,
    issueId: workItem.id,
    projectIdentifier: project?.identifier,
    sequenceId: workItem.sequence_id,
  });

  return (
    <tr className="group hover:bg-surface-2">
      <td className={cn(cellClassName, "pl-3 whitespace-nowrap")}>
        {project && (
          <IssueIdentifier
            projectId={project.id}
            issueTypeId={workItem.type_id}
            projectIdentifier={project.identifier}
            issueSequenceId={workItem.sequence_id}
            size="xs"
            variant="secondary"
          />
        )}
      </td>
      <td className={cn(cellClassName, "max-w-48 min-w-32")}>
        <a
          href={link}
          onClick={(event) => {
            event.preventDefault();
            handleRedirection(workspaceSlug, workItem, isMobile);
          }}
          className="block truncate text-13 text-primary hover:underline"
          title={workItem.name}
        >
          {workItem.name}
        </a>
      </td>
      {columns.map((property) => (
        <td key={property.id} className={cn(cellClassName, "min-w-20 whitespace-nowrap")}>
          <CustomPropertyValueEditor
            property={property}
            projectId={projectId}
            value={getIssueValue(workItem.id, property.id)}
            onChange={(value) => void handleChange(property, value)}
            disabled={!canEdit}
            variant="table-cell"
          />
        </td>
      ))}
    </tr>
  );
});

/** A last row to add a child of the same type by typing its name. */
const QuickAddRow = observer(function QuickAddRow(props: {
  workspaceSlug: string;
  projectId: string;
  parentIssueId: string;
  typeId: string | null;
  columnCount: number;
  subIssueOperations: TSubIssueOperations;
}) {
  const { workspaceSlug, projectId, parentIssueId, typeId, columnCount, subIssueOperations } = props;
  const { t } = useTranslation();
  const { issues } = useIssues(EIssuesStoreType.PROJECT);
  const [name, setName] = useState("");
  const [isSaving, setIsSaving] = useState(false);

  const handleSubmit = async () => {
    const trimmed = name.trim();
    if (!trimmed || isSaving) return;
    setIsSaving(true);
    try {
      await issues.createIssue(workspaceSlug, projectId, {
        name: trimmed,
        parent_id: parentIssueId,
        ...(typeId ? { type_id: typeId } : {}),
      });
      setName("");
      await subIssueOperations.fetchSubIssues(workspaceSlug, projectId, parentIssueId);
    } catch {
      setToast({ type: "error", title: t("common.error.label"), message: t("sub_work_item_table.add_error") });
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <tr>
      <td className={cellClassName} colSpan={columnCount + 2}>
        <input
          value={name}
          onChange={(event) => setName(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter") {
              event.preventDefault();
              void handleSubmit();
            }
          }}
          onBlur={() => void handleSubmit()}
          disabled={isSaving}
          placeholder={t("sub_work_item_table.add_placeholder")}
          aria-label={t("sub_work_item_table.add_placeholder")}
          className="w-full bg-transparent text-13 text-primary outline-none placeholder:text-placeholder"
        />
      </td>
    </tr>
  );
});

/**
 * The children of a work item as a table: one row per child, one column per field of the
 * children's type, and a sum under each number column. Built for invoice line items:
 * quantity, unit price and a calculated total per line, the invoice total underneath.
 */
export const SubIssuesTable = observer(function SubIssuesTable(props: Props) {
  const { workspaceSlug, projectId, parentIssueId, workItems, columns, canEdit, subIssueOperations } = props;
  const { t } = useTranslation();
  const { getIssueValue, getIssueValues, fetchValuesForIssues, getActiveProjectProperties } =
    useIssueCustomProperties();
  const {
    issue: { getIssueById },
  } = useIssueDetail();

  // the values of children not seen before, in one request
  const missingIds = workItems.filter((workItem) => getIssueValues(workItem.id) === undefined).map((item) => item.id);
  const missingKey = missingIds.join(",");
  useEffect(() => {
    if (!missingKey) return;
    void fetchValuesForIssues(workspaceSlug, projectId, missingKey.split(",")).catch(() => undefined);
  }, [workspaceSlug, projectId, missingKey, fetchValuesForIssues]);

  // new rows take the type the existing ones share
  const typeIds = useMemo(() => new Set(workItems.map((workItem) => workItem.type_id ?? null)), [workItems]);
  const newRowTypeId = typeIds.size === 1 ? [...typeIds][0] : null;
  const parentProjectId = getIssueById(parentIssueId)?.project_id ?? projectId;

  // a column gets a sum where the project sums it up the hierarchy, e.g. line totals into the net amount
  const summedIds = getSummedColumnIds(getActiveProjectProperties(projectId));
  const totals = columns.map((property) =>
    summedIds.has(property.id)
      ? sumNumbers(workItems.map((workItem) => getIssueValue(workItem.id, property.id)))
      : undefined
  );
  const hasTotals = totals.some((total) => total !== undefined);

  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-13">
        <thead>
          <tr className="text-left text-11 text-tertiary">
            <th className={cn(cellClassName, "pl-3 font-medium")} colSpan={2}>
              {t("sub_work_item_table.name")}
            </th>
            {columns.map((property) => (
              <th key={property.id} className={cn(cellClassName, "font-medium whitespace-nowrap")}>
                <span className="inline-flex items-center gap-1">
                  <CustomPropertyIcon
                    propertyType={property.property_type}
                    relationType={property.relation_type}
                    className="size-3"
                  />
                  {property.display_name}
                </span>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {workItems.map((workItem) => (
            <SubWorkItemRow
              key={workItem.id}
              workspaceSlug={workspaceSlug}
              workItem={workItem}
              columns={columns}
              canEdit={canEdit}
            />
          ))}
          {canEdit && (
            <QuickAddRow
              workspaceSlug={workspaceSlug}
              projectId={parentProjectId}
              parentIssueId={parentIssueId}
              typeId={newRowTypeId}
              columnCount={columns.length}
              subIssueOperations={subIssueOperations}
            />
          )}
        </tbody>
        {hasTotals && (
          <tfoot>
            <tr className="font-medium text-primary">
              <td className={cn(cellClassName, "pl-3 text-11 text-tertiary")} colSpan={2}>
                {t("sub_work_item_table.total")}
              </td>
              {columns.map((property, index) => (
                <td key={property.id} className={cn(cellClassName, "pl-3.5 whitespace-nowrap tabular-nums")}>
                  {totals[index] === undefined ? "" : formatTableDecimal(totals[index])}
                </td>
              ))}
            </tr>
          </tfoot>
        )}
      </table>
    </div>
  );
});
