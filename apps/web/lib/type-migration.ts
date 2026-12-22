// SPDX-License-Identifier: AGPL-3.0-only
// See the LICENSE file for details.

import type { TIssueCustomProperty, TIssueCustomPropertyValue } from "@plane/types";
import { propertyAppliesToType } from "@plane/types";
import { renderFormattedDate } from "@plane/utils";
import type { TTypeMigrationProperty } from "@/services/issue/issue-type-migration.service";

/** What happens to the values of one property of the old type. Options map old ids to new ids, `null` drops. */
export type TPropertyDecision =
  | { kind: "drop" }
  | { kind: "target"; targetId: string; options: Record<string, string | null> };

const COMPUTED = new Set(["LOOKUP", "ROLLUP", "FORMULA"]);

/** Properties of the new type that can hold the values of `source`. */
export const getCompatibleTargets = (
  source: TTypeMigrationProperty,
  properties: TIssueCustomProperty[],
  replacementTypeId: string
): TIssueCustomProperty[] =>
  properties.filter(
    (property) =>
      property.project === source.project_id &&
      property.is_active &&
      !COMPUTED.has(property.derivation) &&
      propertyAppliesToType(property, replacementTypeId) &&
      property.property_type === source.property_type &&
      property.is_multi === source.is_multi &&
      (property.relation_type ?? null) === (source.relation_type ?? null)
  );

/** The properties whose values need a decision: those the new type has too keep theirs. */
export const getLostProperties = (
  sources: TTypeMigrationProperty[],
  replacementTypeId: string,
  getProperty: (propertyId: string) => TIssueCustomProperty | null
) =>
  sources.filter((source) => {
    const property = getProperty(source.id);
    return !property || !propertyAppliesToType(property, replacementTypeId);
  });

/** The used options of `source` without an option of the same name on `target`. */
export const getUnmatchedOptions = (
  source: TTypeMigrationProperty,
  target: TIssueCustomProperty | null | undefined
) => {
  const names = new Set((target?.options ?? []).map((option) => option.name));
  return source.options.filter((option) => !names.has(option.name));
};

/** Whether every property, and every option without a match by name, has a decision. */
export const isMappingComplete = (
  sources: TTypeMigrationProperty[],
  decisions: Record<string, TPropertyDecision | undefined>,
  getProperty: (propertyId: string) => TIssueCustomProperty | null
) =>
  sources.every((source) => {
    const decision = decisions[source.id];
    if (!decision) return false;
    if (decision.kind === "drop") return true;
    return getUnmatchedOptions(source, getProperty(decision.targetId)).every((option) => option.id in decision.options);
  });

/** The `property_mapping` of a migrate request. */
export const toPropertyMapping = (decisions: Record<string, TPropertyDecision | undefined>) => {
  const mapping: Record<string, { drop: true } | { target: string; options: Record<string, string | null> }> = {};
  for (const [propertyId, decision] of Object.entries(decisions)) {
    if (decision?.kind === "drop") mapping[propertyId] = { drop: true };
    else if (decision) mapping[propertyId] = { target: decision.targetId, options: decision.options };
  }
  return mapping;
};

/**
 * The value one work item holds in `source` as text, undefined when it cannot be shown.
 * The preview lists exactly the options in use, so for one work item those are its values.
 */
export const describeSingleValue = (
  source: TTypeMigrationProperty,
  value: TIssueCustomPropertyValue | undefined,
  userName: (userId: string) => string | undefined
): string | undefined => {
  if (source.property_type === "OPTION") return source.options.map((option) => option.name).join(", ") || undefined;
  if (value === null || value === undefined || value === "" || Array.isArray(value)) return undefined;
  if (source.property_type === "RELATION") return source.relation_type === "USER" ? userName(String(value)) : undefined;
  if (source.property_type === "DATETIME") return renderFormattedDate(String(value)) ?? undefined;
  return String(value);
};
