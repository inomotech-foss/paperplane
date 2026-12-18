/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { sortBy } from "lodash-es";
// hooks
import { useIssueCustomProperties } from "@/hooks/store/use-issue-custom-properties";
import { useIssueDetail } from "@/hooks/store/use-issue-detail";
// local imports
import { getSubWorkItemColumns, getTableTypeIds, showsSubWorkItemTable } from "./columns";

/** The table columns for a work item's children, and whether they show as a table. */
export const useSubWorkItemTable = (projectId: string, parentIssueId: string) => {
  const {
    subIssues: {
      filters: { getSubIssueFilters, getFilteredSubWorkItems },
    },
  } = useIssueDetail();
  const { getActiveProjectProperties } = useIssueCustomProperties();
  const filters = getSubIssueFilters(parentIssueId);
  // rows in the order they were added, like the lines of an invoice
  const children = sortBy(getFilteredSubWorkItems(parentIssueId, filters?.filters ?? {}) ?? [], [
    (workItem) => workItem.sequence_id ?? 0,
  ]);
  const columns = getSubWorkItemColumns(
    getActiveProjectProperties(projectId),
    children.map((workItem) => workItem.type_id)
  );
  // rows are the children with fields of their own (invoice lines); others (tasks) stay in the list
  const tableTypeIds = getTableTypeIds(columns);
  const workItems = children.filter((workItem) => !!workItem.type_id && tableTypeIds.has(workItem.type_id));
  const rowIds = new Set(workItems.map((workItem) => workItem.id));
  const otherIds = children.filter((workItem) => !rowIds.has(workItem.id)).map((workItem) => workItem.id);
  return {
    workItems,
    otherIds,
    columns,
    canShowTable: columns.length > 0,
    showsTable: showsSubWorkItemTable(filters?.displayFilters?.layout, columns.length),
  };
};
