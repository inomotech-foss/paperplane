/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useRef, useState } from "react";
import { Plus, Trash2 } from "lucide-react";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import {
  Dialog,
  DialogActions,
  DialogBody,
  DialogContent,
  DialogHeader,
  DialogHeading,
  DialogMain,
  DialogTitle,
} from "@makeplane/propel/components/dialog";
import type {
  TIssueCustomProperty,
  TIssueCustomPropertyTableColumn,
  TIssueCustomPropertyTableRow,
  TIssueCustomPropertyValue,
} from "@plane/types";
import { getTableColumns } from "@plane/types";
import { cn } from "@plane/utils";
// local imports
import { computeFormula, formatTableDecimal, getTableRows, sumColumn } from "./table-math";
import type { TDraftRow } from "./table-math";

/** The rows as the API takes them: empty cells and computed columns left out. */
const toRows = (columns: TIssueCustomPropertyTableColumn[], drafts: TDraftRow[]): TIssueCustomPropertyTableRow[] => {
  const rows: TIssueCustomPropertyTableRow[] = [];
  for (const draft of drafts) {
    const row: TIssueCustomPropertyTableRow = {};
    for (const column of columns) {
      if (column.formula) continue;
      const cell = draft[column.key];
      if (typeof cell === "boolean") row[column.key] = cell;
      else if (typeof cell === "string" && cell.trim() !== "") row[column.key] = cell.trim();
    }
    if (Object.keys(row).length > 0) rows.push(row);
  }
  return rows;
};

type TCellProps = {
  column: TIssueCustomPropertyTableColumn;
  row: TDraftRow;
  onChange: (value: string | boolean) => void;
  disabled: boolean;
};

const CELL_CLASS =
  "h-7 w-full min-w-20 rounded-sm bg-transparent px-1.5 text-body-xs-regular outline-none hover:bg-layer-transparent-hover focus:bg-layer-transparent-hover";

function TableCell(props: TCellProps) {
  const { column, row, onChange, disabled } = props;
  const { t } = useTranslation();
  const cell = row[column.key];
  const text = typeof cell === "string" ? cell : "";
  if (column.formula) {
    return (
      <span
        className="block px-1.5 text-right text-body-xs-regular text-secondary"
        title={t("work_item_custom_properties.table.computed_readonly")}
      >
        {formatTableDecimal(computeFormula(column, row))}
      </span>
    );
  }
  switch (column.type) {
    case "BOOLEAN":
      return (
        <input
          type="checkbox"
          aria-label={column.name}
          checked={cell === true}
          disabled={disabled}
          onChange={(e) => onChange(e.target.checked)}
        />
      );
    case "OPTION":
      return (
        <select
          aria-label={column.name}
          className={CELL_CLASS}
          value={text}
          disabled={disabled}
          onChange={(e) => onChange(e.target.value)}
        >
          <option value="">—</option>
          {(column.options ?? []).map((option) => (
            <option key={option} value={option}>
              {option}
            </option>
          ))}
        </select>
      );
    case "DATETIME":
      return (
        <input
          type="date"
          aria-label={column.name}
          className={CELL_CLASS}
          value={text.slice(0, 10)}
          disabled={disabled}
          onChange={(e) => onChange(e.target.value)}
        />
      );
    case "DECIMAL":
      return (
        <input
          type="text"
          inputMode="decimal"
          aria-label={column.name}
          className={cn(CELL_CLASS, "text-right", { "text-danger-primary": text !== "" && Number.isNaN(Number(text)) })}
          value={text}
          disabled={disabled}
          onChange={(e) => onChange(e.target.value.replace(",", "."))}
        />
      );
    default:
      return (
        <input
          type="text"
          aria-label={column.name}
          className={cn(CELL_CLASS, "min-w-48")}
          value={text}
          disabled={disabled}
          onChange={(e) => onChange(e.target.value)}
        />
      );
  }
}

type TTableValueDialogProps = {
  property: TIssueCustomProperty;
  value: TIssueCustomPropertyValue | undefined;
  isOpen: boolean;
  onClose: () => void;
  onSave: (rows: TIssueCustomPropertyTableRow[]) => Promise<void> | void;
  disabled: boolean;
};

/** The rows of a TABLE property in a grid: add, edit and delete rows, then save them at once. */
export function TableValueDialog(props: TTableValueDialogProps) {
  const { property, value, isOpen, onClose, onSave, disabled } = props;
  const { t } = useTranslation();
  const columns = getTableColumns(property);
  // each row gets an id of its own while it is edited, for React to tell the rows apart
  const [rows, setRows] = useState<{ id: number; cells: TDraftRow }[]>(() =>
    getTableRows(value).map((row, index) => ({ id: index, cells: { ...row } }))
  );
  const nextId = useRef(rows.length);
  const drafts = rows.map((row) => row.cells);

  const addRow = () => {
    const id = nextId.current;
    nextId.current += 1;
    setRows((current) => [...current, { id, cells: {} }]);
  };
  const [isSaving, setIsSaving] = useState(false);

  const setCell = (index: number, key: string, cell: string | boolean) =>
    setRows((current) =>
      current.map((row, i) => (i === index ? { ...row, cells: { ...row.cells, [key]: cell } } : row))
    );

  const handleSave = async () => {
    setIsSaving(true);
    try {
      await onSave(toRows(columns, drafts));
      onClose();
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <Dialog
      open={isOpen}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
    >
      <DialogContent size="xl">
        <DialogMain>
          <DialogHeader>
            <DialogHeading>
              <DialogTitle>{property.display_name}</DialogTitle>
            </DialogHeading>
          </DialogHeader>
          <DialogBody>
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-body-xs-regular">
                <thead>
                  <tr className="border-b border-subtle text-left text-secondary">
                    {columns.map((column) => (
                      <th
                        key={column.key}
                        className={cn("px-1.5 py-1 font-medium", { "text-right": column.type === "DECIMAL" })}
                      >
                        {column.name}
                        {column.required && <span className="text-danger-primary"> *</span>}
                      </th>
                    ))}
                    <th className="w-8">
                      <span className="sr-only">{t("work_item_custom_properties.table.delete_row")}</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map(({ id, cells: row }, index) => (
                    <tr key={id} className="border-b border-subtle">
                      {columns.map((column) => (
                        <td key={column.key} className="py-0.5">
                          <TableCell
                            column={column}
                            row={row}
                            disabled={disabled}
                            onChange={(cell) => setCell(index, column.key, cell)}
                          />
                        </td>
                      ))}
                      <td className="text-center">
                        {!disabled && (
                          <button
                            type="button"
                            className="rounded-sm p-1 text-tertiary hover:bg-layer-transparent-hover hover:text-danger-primary"
                            aria-label={t("work_item_custom_properties.table.delete_row")}
                            onClick={() => setRows((current) => current.filter((_, i) => i !== index))}
                          >
                            <Trash2 className="size-3.5" />
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
                {drafts.length > 0 && columns.some((column) => column.formula) && (
                  <tfoot>
                    <tr className="text-body-xs-medium">
                      {columns.map((column, index) => (
                        <td key={column.key} className={cn("px-1.5 py-1", { "text-right": column.formula })}>
                          {column.formula
                            ? formatTableDecimal(sumColumn(column, drafts))
                            : index === 0
                              ? t("work_item_custom_properties.table.total")
                              : null}
                        </td>
                      ))}
                      <td>
                        <span className="sr-only">{t("work_item_custom_properties.table.total")}</span>
                      </td>
                    </tr>
                  </tfoot>
                )}
              </table>
              {drafts.length === 0 && (
                <p className="py-3 text-body-xs-regular text-tertiary">
                  {t("work_item_custom_properties.table.empty")}
                </p>
              )}
            </div>
            {!disabled && (
              <div className="pt-2">
                <Button
                  variant="secondary"
                  size="xs"
                  stretch="auto"
                  icon={<Plus className="size-3.5" />}
                  label={t("work_item_custom_properties.table.add_row")}
                  onClick={addRow}
                />
              </div>
            )}
          </DialogBody>
        </DialogMain>
        <DialogActions>
          <Button variant="secondary" size="sm" stretch="auto" label={t("common.cancel")} onClick={onClose} />
          {!disabled && (
            <Button
              variant="primary"
              size="sm"
              stretch="auto"
              loading={isSaving}
              label={t("save")}
              onClick={() => void handleSave()}
            />
          )}
        </DialogActions>
      </DialogContent>
    </Dialog>
  );
}

type TTableValueEditorProps = {
  property: TIssueCustomProperty;
  value: TIssueCustomPropertyValue | undefined;
  onChange: (value: TIssueCustomPropertyValue) => void;
  disabled: boolean;
};

/** The sidebar cell of a TABLE property: the number of rows (and the totals), opening the grid. */
export function TableValueEditor(props: TTableValueEditorProps) {
  const { property, value, onChange, disabled } = props;
  const { t } = useTranslation();
  const [isOpen, setIsOpen] = useState(false);
  const rows = getTableRows(value);
  const columns = getTableColumns(property);
  const totals: string[] = [];
  for (const column of columns) {
    const total = column.formula ? formatTableDecimal(sumColumn(column, rows)) : "";
    if (total !== "") totals.push(total);
  }
  const summary =
    rows.length === 0
      ? t("work_item_custom_properties.table.empty")
      : [t("work_item_custom_properties.table.rows", { count: rows.length }), ...totals].join(" · ");

  return (
    <>
      <button
        type="button"
        className="h-full w-full truncate rounded-sm px-2 py-0.5 text-left text-body-xs-regular hover:bg-layer-transparent-hover"
        onClick={() => setIsOpen(true)}
      >
        <span className={cn({ "text-placeholder": rows.length === 0 })}>{summary}</span>
      </button>
      {isOpen && (
        <TableValueDialog
          property={property}
          value={value}
          isOpen={isOpen}
          onClose={() => setIsOpen(false)}
          onSave={(next) => onChange(next.length > 0 ? next : null)}
          disabled={disabled}
        />
      )}
    </>
  );
}
