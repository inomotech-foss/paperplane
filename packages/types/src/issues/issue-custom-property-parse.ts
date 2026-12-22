// SPDX-License-Identifier: AGPL-3.0-only
// See the LICENSE file for details.

import type { ApiSchema } from "@plane/api-types";
import { z } from "zod";
import { isRecord, isStringArray } from "../narrow";
import type {
  TBulkIssueCustomPropertyValues,
  TIssueCustomProperty,
  TIssueCustomPropertyDerivationConfig,
  TIssueCustomPropertyTableColumn,
  TIssueCustomPropertyTableRow,
  TIssueCustomPropertyValue,
  TIssueCustomPropertyValueMap,
  TIssueCustomPropertyValuesResponse,
} from "./issue-custom-property";

const lookupConfigSchema = z.object({
  issue_type: z.string(),
  source: z.string(),
  include_self: z.boolean(),
});

const rollupConfigSchema = z.object({
  source: z.string(),
  function: z.enum(["sum", "avg", "min", "max", "count", "earliest", "latest", "count_true", "percent_true"]),
  scope: z.enum(["children", "descendants"]),
  issue_type: z.string().nullable(),
  include_self: z.boolean(),
});

const formulaConfigSchema = z.object({ multiply: z.array(z.string()) });

/** The backend validates derivation_config, so anything else means no derivation settings. */
export function parseDerivationConfig(value: unknown): TIssueCustomPropertyDerivationConfig {
  const formula = formulaConfigSchema.safeParse(value);
  if (formula.success) return formula.data;
  const rollup = rollupConfigSchema.safeParse(value);
  if (rollup.success) return rollup.data;
  const lookup = lookupConfigSchema.safeParse(value);
  if (lookup.success) return lookup.data;
  return {};
}

const tableColumnSchema = z.object({
  key: z.string(),
  name: z.string(),
  type: z.enum(["TEXT", "DECIMAL", "DATETIME", "BOOLEAN", "OPTION"]),
  required: z.boolean().default(false),
  options: z.array(z.string()).optional(),
  formula: z.object({ multiply: z.array(z.string()) }).optional(),
});

/** The columns of a TABLE property; the backend validates them, so a bad one is left out. */
export function getTableColumns(property: Pick<TIssueCustomProperty, "settings">): TIssueCustomPropertyTableColumn[] {
  const columns = property.settings["columns"];
  if (!Array.isArray(columns)) return [];
  const parsed: TIssueCustomPropertyTableColumn[] = [];
  for (const column of columns) {
    const result = tableColumnSchema.safeParse(column);
    if (!result.success) continue;
    const { options, formula, ...rest } = result.data;
    parsed.push({ ...rest, ...(options ? { options } : {}), ...(formula ? { formula } : {}) });
  }
  return parsed;
}

export const isTableRow = (value: unknown): value is TIssueCustomPropertyTableRow =>
  isRecord(value) && Object.values(value).every((cell) => typeof cell === "string" || typeof cell === "boolean");

export const isTableRows = (value: unknown): value is TIssueCustomPropertyTableRow[] =>
  Array.isArray(value) && value.every((row) => isTableRow(row));

export const isIssueCustomPropertyValue = (value: unknown): value is TIssueCustomPropertyValue =>
  value === null ||
  typeof value === "string" ||
  typeof value === "number" ||
  typeof value === "boolean" ||
  isStringArray(value) ||
  isTableRows(value);

/** Keeps the entries whose value has a shape the client can show. */
export function parsePropertyValueMap(value: unknown): TIssueCustomPropertyValueMap {
  if (!isRecord(value)) return {};
  const map: TIssueCustomPropertyValueMap = {};
  for (const [key, entry] of Object.entries(value)) if (isIssueCustomPropertyValue(entry)) map[key] = entry;
  return map;
}

/** Whether work items of this type have the property. */
export const propertyAppliesToType = (
  property: Pick<TIssueCustomProperty, "issue_types">,
  issueTypeId: string | null | undefined
): boolean => property.issue_types.length === 0 || (!!issueTypeId && property.issue_types.includes(issueTypeId));

export function parseIssueCustomProperty(property: ApiSchema<"IssueProperty">): TIssueCustomProperty {
  // `issue_type` is the first of `issue_types`, for older API clients
  const { issue_type: _firstType, ...rest } = property;
  return {
    ...rest,
    issue_types: property.issue_types,
    relation_type: property.relation_type || null,
    settings: isRecord(property.settings) ? property.settings : {},
    derivation_config: parseDerivationConfig(property.derivation_config),
  };
}

export function parsePropertyValuesResponse(response: ApiSchema<"PropertyValues">): TIssueCustomPropertyValuesResponse {
  const derived: NonNullable<TIssueCustomPropertyValuesResponse["derived"]> = {};
  for (const [propertyId, source] of Object.entries(response.derived))
    derived[propertyId] = { source_issue_id: source.source_issue_id ?? null };
  return {
    values: parsePropertyValueMap(response.values),
    display: parsePropertyValueMap(response.display),
    derived,
  };
}

export function parseBulkPropertyValues(response: Record<string, unknown>): TBulkIssueCustomPropertyValues {
  const values: TBulkIssueCustomPropertyValues = {};
  for (const [issueId, map] of Object.entries(response)) values[issueId] = parsePropertyValueMap(map);
  return values;
}
