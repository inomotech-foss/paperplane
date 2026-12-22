/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";
import type { TIssueCustomProperty } from "@plane/types";
import { EIssueLayoutTypes } from "@plane/types";
import {
  getSubWorkItemColumns,
  getSummedColumnIds,
  getTableTypeIds,
  showsSubWorkItemTable,
  sumNumbers,
} from "./columns";

const property = (fields: Partial<TIssueCustomProperty>): TIssueCustomProperty => ({
  id: "p",
  name: "p",
  display_name: "P",
  property_type: "DECIMAL",
  is_multi: false,
  relation_type: null,
  is_active: true,
  is_required: false,
  sort_order: 1,
  settings: {},
  options: [],
  project: "project",
  workspace: "workspace",
  issue_types: [],
  derivation: "NONE",
  derivation_config: {},
  ...fields,
});

describe("sub-work item table", () => {
  it("shows the fields of the children's types, not the shared ones", () => {
    const quantity = property({ id: "qty", issue_types: ["line"] });
    const price = property({ id: "price", issue_types: ["line"] });
    const customer = property({ id: "customer" });
    const note = property({ id: "note", issue_types: ["invoice", "line"] });
    const poNumber = property({ id: "po", issue_types: ["invoice"] });
    const rows = property({ id: "rows", issue_types: ["line"], property_type: "TABLE" });

    expect(getSubWorkItemColumns([quantity, customer, note, poNumber, price, rows], ["line", null, "line"])).toEqual([
      quantity,
      note,
      price,
    ]);
    expect(getSubWorkItemColumns([quantity], [undefined])).toEqual([]);
  });

  it("puts only children of types with fields in the table", () => {
    const quantity = property({ id: "qty", issue_types: ["line"] });
    expect(getTableTypeIds([quantity])).toEqual(new Set(["line"]));
    expect(getTableTypeIds([])).toEqual(new Set());
  });

  it("sums the columns a roll-up adds up", () => {
    const net = property({
      id: "net",
      derivation: "ROLLUP",
      derivation_config: { source: "total", function: "sum", scope: "children", issue_type: null, include_self: false },
    });
    const count = property({
      id: "count",
      derivation: "ROLLUP",
      derivation_config: { source: "qty", function: "count", scope: "children", issue_type: null, include_self: false },
    });
    expect(getSummedColumnIds([net, count, property({ id: "qty" })])).toEqual(new Set(["total"]));
  });

  it("sums the numbers a column has", () => {
    expect(sumNumbers([3601.5, 250, null, undefined])).toBe(3851.5);
    expect(sumNumbers(["2", "", "x"])).toBe(2);
    expect(sumNumbers([null, undefined])).toBeUndefined();
  });

  it("shows a table for line items only, unless the person picks a layout", () => {
    const amount = property({ id: "amount", issue_types: ["quote"] });
    const net = property({ id: "net", issue_types: ["quote"], derivation: "ROLLUP" });
    const total = property({ id: "total", issue_types: ["line"], derivation: "FORMULA" });

    expect(showsSubWorkItemTable(undefined, [amount, total])).toBe(true);
    expect(showsSubWorkItemTable(undefined, [amount, net])).toBe(false);
    expect(showsSubWorkItemTable(undefined, [])).toBe(false);
    expect(showsSubWorkItemTable(EIssueLayoutTypes.LIST, [total])).toBe(false);
    expect(showsSubWorkItemTable(EIssueLayoutTypes.SPREADSHEET, [amount])).toBe(true);
    expect(showsSubWorkItemTable(EIssueLayoutTypes.SPREADSHEET, [])).toBe(false);
  });
});
