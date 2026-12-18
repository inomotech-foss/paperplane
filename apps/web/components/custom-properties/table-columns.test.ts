// SPDX-License-Identifier: AGPL-3.0-only
// See the LICENSE file for details.

import { describe, expect, it } from "vitest";
import { getTableColumns } from "@plane/types";
import type { TTableColumnDraft } from "./table-columns";
import { columnKeyFromName, toApiColumns, toColumnDrafts } from "./table-columns";
import { computeFormula, sumColumn } from "../issues/issue-detail/custom-properties/table-math";

const draft = (fields: Partial<TTableColumnDraft>): TTableColumnDraft => ({
  key: "new_0",
  isNew: true,
  name: "",
  type: "TEXT",
  required: false,
  optionsText: "",
  formula: null,
  ...fields,
});

describe("columnKeyFromName", () => {
  it("makes a key of lowercase letters, digits and underscores", () => {
    expect(columnKeyFromName("Unit price", new Set())).toBe("unit_price");
    expect(columnKeyFromName("1. Item ID", new Set())).toBe("item_id");
    expect(columnKeyFromName("€", new Set())).toBe("column");
  });

  it("avoids keys that are taken", () => {
    expect(columnKeyFromName("Total", new Set(["total"]))).toBe("total_2");
  });
});

describe("toApiColumns", () => {
  it("is undefined until every column has a name", () => {
    expect(toApiColumns([])).toBeUndefined();
    expect(toApiColumns([draft({ name: " " })])).toBeUndefined();
  });

  it("keys new columns by name and points the formula at the new keys", () => {
    const columns = toApiColumns([
      draft({ key: "item_id", isNew: false, name: "Item ID" }),
      draft({ key: "new_1", name: "Unit", type: "OPTION", optionsText: "pcs, h, pcs, " }),
      draft({ key: "new_2", name: "Quantity", type: "DECIMAL", required: true }),
      draft({ key: "new_3", name: "Unit price", type: "DECIMAL" }),
      draft({ key: "new_4", name: "Total", type: "DECIMAL", required: true, formula: ["new_2", "new_3"] }),
    ]);

    expect(columns).toEqual([
      { key: "item_id", name: "Item ID", type: "TEXT", required: false },
      { key: "unit", name: "Unit", type: "OPTION", required: false, options: ["pcs", "h"] },
      { key: "quantity", name: "Quantity", type: "DECIMAL", required: true },
      { key: "unit_price", name: "Unit price", type: "DECIMAL", required: false },
      {
        key: "total",
        name: "Total",
        type: "DECIMAL",
        required: false,
        formula: { multiply: ["quantity", "unit_price"] },
      },
    ]);
  });

  it("round-trips the columns of a property", () => {
    const settings = {
      columns: [
        { key: "quantity", name: "Quantity", type: "DECIMAL", required: true },
        { key: "price", name: "Price", type: "DECIMAL", required: false },
        { key: "total", name: "Total", type: "DECIMAL", required: false, formula: { multiply: ["quantity", "price"] } },
      ],
    };
    expect(toApiColumns(toColumnDrafts(getTableColumns({ settings })))).toEqual(settings.columns);
  });
});

describe("table formulas", () => {
  const total = {
    key: "total",
    name: "Total",
    type: "DECIMAL" as const,
    required: false,
    formula: { multiply: ["q", "p"] },
  };

  it("multiplies the factor cells and waits for all of them", () => {
    expect(computeFormula(total, { q: "450", p: "68.90" })).toBeCloseTo(31005);
    expect(computeFormula(total, { q: "450" })).toBeUndefined();
    expect(computeFormula(total, { q: "450", p: "many" })).toBeUndefined();
  });

  it("sums a computed column over the rows", () => {
    expect(
      sumColumn(total, [
        { q: "450", p: "68.90" },
        { q: "450", p: "63.60" },
      ])
    ).toBeCloseTo(59625);
    expect(sumColumn(total, [{}])).toBeUndefined();
  });
});
