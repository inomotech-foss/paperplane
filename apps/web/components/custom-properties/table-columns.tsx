/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { Plus, Trash2 } from "lucide-react";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import type {
  TIssueCustomProperty,
  TIssueCustomPropertyTableColumn,
  TIssueCustomPropertyTableColumnType,
} from "@plane/types";
import { getTableColumns, ISSUE_CUSTOM_PROPERTY_TABLE_COLUMN_TYPES, isOneOf } from "@plane/types";
import { cn } from "@plane/utils";

/** A column while the property is edited. A new column gets its key from its name on save. */
export type TTableColumnDraft = {
  key: string;
  isNew: boolean;
  name: string;
  type: TIssueCustomPropertyTableColumnType;
  required: boolean;
  optionsText: string;
  /** The two DECIMAL columns a computed column multiplies, or null for a column people fill in. */
  formula: [string, string] | null;
};

const INPUT_CLASS =
  "h-7 rounded-sm border border-subtle bg-transparent px-1.5 text-body-xs-regular outline-none focus:border-strong";

/** The drafts of the columns a property has. */
export const toColumnDrafts = (columns: TIssueCustomPropertyTableColumn[]): TTableColumnDraft[] =>
  columns.map((column) => {
    const factors = column.formula?.multiply ?? [];
    return {
      key: column.key,
      isNew: false,
      name: column.name,
      type: column.type,
      required: column.required,
      optionsText: (column.options ?? []).join(", "),
      formula: factors.length === 2 ? [factors[0], factors[1]] : null,
    };
  });

/** A column key from a name: lowercase letters, digits and underscores, starting with a letter. */
export const columnKeyFromName = (name: string, taken: Set<string>): string => {
  const base =
    name
      .toLowerCase()
      .normalize("NFKD")
      .replace(/[^a-z0-9]+/g, "_")
      .replace(/^[^a-z]+/, "")
      .replace(/_+$/, "")
      .slice(0, 36) || "column";
  let key = base;
  for (let suffix = 2; taken.has(key); suffix++) key = `${base}_${suffix}`;
  return key;
};

/** The columns as the API takes them; undefined while one has no name. */
export const toApiColumns = (drafts: TTableColumnDraft[]): TIssueCustomPropertyTableColumn[] | undefined => {
  if (drafts.length === 0 || drafts.some((draft) => !draft.name.trim())) return undefined;
  const taken = new Set<string>();
  for (const draft of drafts) if (!draft.isNew) taken.add(draft.key);
  const keys = new Map<TTableColumnDraft, string>();
  for (const draft of drafts) {
    if (!draft.isNew) keys.set(draft, draft.key);
    else {
      const key = columnKeyFromName(draft.name, taken);
      taken.add(key);
      keys.set(draft, key);
    }
  }
  // a formula names its factors by the draft keys, which new columns only get here
  const byDraftKey = new Map(drafts.map((draft) => [draft.key, keys.get(draft) ?? draft.key]));
  return drafts.map((draft) => {
    const column: TIssueCustomPropertyTableColumn = {
      key: keys.get(draft) ?? draft.key,
      name: draft.name.trim(),
      type: draft.type,
      required: draft.formula ? false : draft.required,
    };
    if (draft.type === "OPTION")
      column.options = draft.optionsText
        .split(",")
        .map((option) => option.trim())
        .filter((option, index, all) => option !== "" && all.indexOf(option) === index);
    if (draft.type === "DECIMAL" && draft.formula)
      column.formula = { multiply: draft.formula.map((factor) => byDraftKey.get(factor) ?? factor) };
    return column;
  });
};

/** The columns being edited in the property form, and the columns to save (undefined while incomplete). */
export const useTableColumnsDraft = (propertyToUpdate?: TIssueCustomProperty) => {
  const [columns, setColumns] = useState<TTableColumnDraft[]>(() =>
    propertyToUpdate ? toColumnDrafts(getTableColumns(propertyToUpdate)) : []
  );
  return { columns, setColumns, apiColumns: toApiColumns(columns) };
};

type TTableColumnsEditorProps = {
  columns: TTableColumnDraft[];
  onChange: (columns: TTableColumnDraft[]) => void;
  /** Whether a column still lacks a name, which blocks saving. */
  incomplete: boolean;
};

let nextDraftId = 0;

/** The columns of a TABLE property: name, type, whether required, options and the product formula. */
export function TableColumnsEditor(props: TTableColumnsEditorProps) {
  const { columns, onChange, incomplete } = props;
  const { t } = useTranslation();

  const update = (index: number, patch: Partial<TTableColumnDraft>) =>
    onChange(columns.map((column, i) => (i === index ? { ...column, ...patch } : column)));

  const factorCandidates = (self: TTableColumnDraft) =>
    columns.filter((column) => column !== self && column.type === "DECIMAL" && !column.formula);

  return (
    <div className="flex flex-col gap-1.5 border-t border-subtle pt-2">
      <span className="text-body-xs-medium text-secondary">{t("work_item_custom_properties.table.columns")}</span>
      {columns.map((column, index) => {
        const candidates = factorCandidates(column);
        return (
          <div key={column.key} className="flex flex-wrap items-center gap-1.5">
            <input
              className={cn(INPUT_CLASS, "w-44")}
              value={column.name}
              placeholder={t("work_item_custom_properties.table.column_name")}
              aria-label={t("work_item_custom_properties.table.column_name")}
              onChange={(e) => update(index, { name: e.target.value })}
            />
            <select
              className={INPUT_CLASS}
              value={column.type}
              disabled={!column.isNew}
              aria-label={t("work_item_custom_properties.table.columns")}
              onChange={(e) => {
                const type = e.target.value;
                if (isOneOf(ISSUE_CUSTOM_PROPERTY_TABLE_COLUMN_TYPES, type))
                  update(index, { type, formula: type === "DECIMAL" ? column.formula : null });
              }}
            >
              {ISSUE_CUSTOM_PROPERTY_TABLE_COLUMN_TYPES.map((type) => (
                <option key={type} value={type}>
                  {t(`work_item_custom_properties.types.${type.toLowerCase()}`)}
                </option>
              ))}
            </select>
            {column.type === "OPTION" && (
              <input
                className={cn(INPUT_CLASS, "w-56")}
                value={column.optionsText}
                placeholder={t("work_item_custom_properties.table.options_placeholder")}
                aria-label={t("work_item_custom_properties.table.options_placeholder")}
                onChange={(e) => update(index, { optionsText: e.target.value })}
              />
            )}
            {column.type === "DECIMAL" && candidates.length >= 2 && (
              <select
                className={INPUT_CLASS}
                value={column.formula ? "computed" : "entered"}
                aria-label={t("work_item_custom_properties.table.computed")}
                onChange={(e) =>
                  update(index, {
                    formula: e.target.value === "computed" ? [candidates[0].key, candidates[1].key] : null,
                    required: false,
                  })
                }
              >
                <option value="entered">{t("work_item_custom_properties.table.entered")}</option>
                <option value="computed">{t("work_item_custom_properties.table.computed")}</option>
              </select>
            )}
            {column.formula && (
              <>
                {[0, 1].map((position) => (
                  <span key={position} className="flex items-center gap-1.5">
                    {position === 1 && (
                      <span className="text-tertiary">{t("work_item_custom_properties.table.times")}</span>
                    )}
                    <select
                      className={INPUT_CLASS}
                      value={column.formula?.[position] ?? ""}
                      aria-label={t("work_item_custom_properties.table.computed")}
                      onChange={(e) => {
                        const formula: [string, string] = column.formula ? [...column.formula] : ["", ""];
                        formula[position] = e.target.value;
                        update(index, { formula });
                      }}
                    >
                      {candidates.map((candidate) => (
                        <option key={candidate.key} value={candidate.key}>
                          {candidate.name || candidate.key}
                        </option>
                      ))}
                    </select>
                  </span>
                ))}
              </>
            )}
            {!column.formula && (
              <label className="flex items-center gap-1 text-body-xs-regular text-secondary">
                <input
                  type="checkbox"
                  checked={column.required}
                  onChange={(e) => update(index, { required: e.target.checked })}
                />
                {t("work_item_custom_properties.table.required")}
              </label>
            )}
            <button
              type="button"
              className="rounded-sm p-1 text-tertiary hover:bg-layer-transparent-hover hover:text-danger-primary"
              aria-label={t("work_item_custom_properties.table.remove_column")}
              onClick={() =>
                onChange(
                  // a formula that multiplies the removed column goes back to being entered
                  columns.flatMap((other, i) =>
                    i === index ? [] : [other.formula?.includes(column.key) ? { ...other, formula: null } : other]
                  )
                )
              }
            >
              <Trash2 className="size-3.5" />
            </button>
          </div>
        );
      })}
      {incomplete && (
        <span className="text-body-xs-regular text-tertiary">
          {t("work_item_custom_properties.table.needs_columns")}
        </span>
      )}
      <div>
        <Button
          variant="secondary"
          size="xs"
          stretch="auto"
          icon={<Plus className="size-3.5" />}
          label={t("work_item_custom_properties.table.add_column")}
          onClick={() =>
            onChange([
              ...columns,
              {
                key: `new_${nextDraftId++}`,
                isNew: true,
                name: "",
                type: "TEXT",
                required: false,
                optionsText: "",
                formula: null,
              },
            ])
          }
        />
      </div>
    </div>
  );
}
