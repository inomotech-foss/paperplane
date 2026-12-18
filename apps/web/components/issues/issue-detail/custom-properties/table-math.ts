/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type {
  TIssueCustomPropertyTableColumn,
  TIssueCustomPropertyTableRow,
  TIssueCustomPropertyValue,
} from "@plane/types";
import { isTableRows } from "@plane/types";

/** A cell while it is edited: every input holds text, a checkbox a boolean. */
export type TDraftRow = Record<string, string | boolean>;

/** The product of the factor columns of a computed column, or undefined while one is missing. */
export const computeFormula = (column: TIssueCustomPropertyTableColumn, row: TDraftRow): number | undefined => {
  const factors = column.formula?.multiply ?? [];
  if (factors.length === 0) return undefined;
  let product = 1;
  for (const key of factors) {
    const cell = row[key];
    if (typeof cell !== "string" || cell.trim() === "") return undefined;
    const number = Number(cell);
    if (Number.isNaN(number)) return undefined;
    product *= number;
  }
  return product;
};

/** A decimal for display, grouped by thousands, with the decimals it has (at most 10). */
export const formatTableDecimal = (value: number | string | undefined): string => {
  if (value === undefined || value === "") return "";
  const number = typeof value === "number" ? value : Number(value);
  if (Number.isNaN(number)) return String(value);
  const decimals = typeof value === "string" && value.includes(".") ? Math.min(value.split(".")[1].length, 10) : 2;
  return number.toLocaleString(undefined, { minimumFractionDigits: decimals, maximumFractionDigits: 10 });
};

/** The sum of a decimal column over the rows, for the footer. */
export const sumColumn = (column: TIssueCustomPropertyTableColumn, rows: TDraftRow[]): number | undefined => {
  let total = 0;
  let any = false;
  for (const row of rows) {
    const value = column.formula ? computeFormula(column, row) : Number(row[column.key]);
    if (value === undefined || Number.isNaN(value)) continue;
    total += value;
    any = true;
  }
  return any ? total : undefined;
};

/** The rows of a value, or none. */
export const getTableRows = (value: TIssueCustomPropertyValue | undefined): TIssueCustomPropertyTableRow[] =>
  isTableRows(value) ? value : [];
