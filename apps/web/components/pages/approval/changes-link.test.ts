/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";
// local imports
import { changesSinceInForceParams } from "./changes-link";

describe("changesSinceInForceParams", () => {
  it("opens the current page compared with the version in force", () => {
    expect(changesSinceInForceParams()).toEqual({ paneTab: "info", version: "current", compare: "in_force" });
  });

  it("opens a saved version, such as the one under review, compared with the version in force", () => {
    expect(changesSinceInForceParams("v7")).toEqual({ paneTab: "info", version: "v7", compare: "in_force" });
  });
});
