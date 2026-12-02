/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";
// plane imports
import type { TPageVersion } from "@plane/types";
// local imports
import {
  COMPARE_IN_FORCE,
  COMPARE_PREVIOUS,
  CURRENT_PAGE_VERSION,
  compareVersionId,
  previousVersionId,
} from "./compare";

const version = (id: string, lastSavedAt: string): TPageVersion => ({
  created_at: lastSavedAt,
  created_by: null,
  id,
  last_saved_at: lastSavedAt,
  owned_by: "user",
  page: "page",
  updated_at: lastSavedAt,
  updated_by: null,
  workspace: "workspace",
});

// listed out of order on purpose: the API sorts by creation, not by save time
const versions = [
  version("v2", "2026-11-02T10:00:00Z"),
  version("v1", "2026-11-01T10:00:00Z"),
  version("v3", "2026-11-03T10:00:00Z"),
];

describe("previousVersionId", () => {
  it("finds the version saved just before the active one", () => {
    expect(previousVersionId(versions, "v3")).toBe("v2");
    expect(previousVersionId(versions, "v2")).toBe("v1");
  });

  it("has nothing before the oldest version", () => {
    expect(previousVersionId(versions, "v1")).toBeNull();
  });

  it("takes the latest saved version as the one before the current page", () => {
    expect(previousVersionId(versions, CURRENT_PAGE_VERSION)).toBe("v3");
  });

  it("is null for an unknown version or no versions", () => {
    expect(previousVersionId(versions, "nope")).toBeNull();
    expect(previousVersionId(undefined, "v2")).toBeNull();
    expect(previousVersionId(versions, null)).toBeNull();
  });
});

describe("compareVersionId", () => {
  const base = { versions, activeVersion: "v3", inForceVersionId: "v1" };

  it("compares with nothing while changes are not highlighted", () => {
    expect(compareVersionId({ ...base, target: null })).toBeNull();
  });

  it("compares with the previous version", () => {
    expect(compareVersionId({ ...base, target: COMPARE_PREVIOUS })).toBe("v2");
  });

  it("compares with the version in force", () => {
    expect(compareVersionId({ ...base, target: COMPARE_IN_FORCE })).toBe("v1");
    expect(compareVersionId({ ...base, activeVersion: CURRENT_PAGE_VERSION, target: COMPARE_IN_FORCE })).toBe("v1");
  });

  it("has no version in force to compare with when nothing is in force", () => {
    expect(compareVersionId({ ...base, inForceVersionId: null, target: COMPARE_IN_FORCE })).toBeNull();
  });

  it("compares with a version picked by id", () => {
    expect(compareVersionId({ ...base, target: "v1" })).toBe("v1");
  });

  it("never compares a version with itself", () => {
    expect(compareVersionId({ ...base, target: "v3" })).toBeNull();
    expect(compareVersionId({ ...base, activeVersion: "v1", target: COMPARE_IN_FORCE })).toBeNull();
  });
});
