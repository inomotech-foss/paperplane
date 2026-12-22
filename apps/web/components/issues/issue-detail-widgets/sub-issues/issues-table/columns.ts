/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { TIssueCustomProperty, TIssueCustomPropertyValue } from "@plane/types";
import { EIssueLayoutTypes } from "@plane/types";

/**
 * The columns of the sub-work item table: the fields scoped to the types of the children,
 * in the project's order. Fields every type has (unscoped) and tables are left out, so an
 * invoice's line items show their own fields: quantity, unit price, total...
 */
export const getSubWorkItemColumns = (
  properties: TIssueCustomProperty[],
  childTypeIds: Iterable<string | null | undefined>
): TIssueCustomProperty[] => {
  const typeIds = new Set([...childTypeIds].filter((typeId): typeId is string => !!typeId));
  return properties.filter(
    (property) => property.issue_types.some((typeId) => typeIds.has(typeId)) && property.property_type !== "TABLE"
  );
};

/**
 * The fields the project sums up the hierarchy (the source of a "sum" roll-up), e.g. the
 * line total an invoice's net amount adds up. Only those get a sum under their column:
 * adding up quantities or unit prices would mean nothing.
 */
export const getSummedColumnIds = (properties: TIssueCustomProperty[]): Set<string> => {
  const ids = new Set<string>();
  for (const property of properties) {
    const config = property.derivation_config;
    if (property.derivation === "ROLLUP" && "function" in config && config.function === "sum") ids.add(config.source);
  }
  return ids;
};

/** The types among the children that have fields of their own: their children are the table's rows. */
export const getTableTypeIds = (columns: TIssueCustomProperty[]): Set<string> =>
  new Set(columns.flatMap((property) => property.issue_types));

/** The sum of a number column over the rows, or undefined when no row has a value. */
export const sumNumbers = (values: (TIssueCustomPropertyValue | undefined)[]): number | undefined => {
  let total = 0;
  let any = false;
  for (const value of values) {
    const number = typeof value === "number" ? value : typeof value === "string" ? Number(value) : Number.NaN;
    if (value === "" || Number.isNaN(number)) continue;
    total += number;
    any = true;
  }
  return any ? total : undefined;
};

/**
 * Whether the children show as a table. A layout picked by the person wins; otherwise only
 * line items do: children with a calculated field, such as a total of quantity times price.
 * Other children (the quotes of a deal) can have many fields, so they start as a list.
 */
export const showsSubWorkItemTable = (layout: EIssueLayoutTypes | undefined, columns: TIssueCustomProperty[]) =>
  layout === undefined
    ? columns.some((property) => property.derivation === "FORMULA")
    : layout === EIssueLayoutTypes.SPREADSHEET && columns.length > 0;
