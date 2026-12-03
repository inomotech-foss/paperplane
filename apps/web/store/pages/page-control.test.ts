/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";
import { canLockPage } from "./page-control";

const page = { frozenAt: null, managedBy: null, isOwner: false, isProjectAdmin: false };

describe("canLockPage", () => {
  it("lets the owner and project admins lock an ordinary page", () => {
    expect(canLockPage({ ...page, isOwner: true })).toBe(true);
    expect(canLockPage({ ...page, isProjectAdmin: true })).toBe(true);
    expect(canLockPage(page)).toBe(false);
  });

  it("leaves a managed page to project admins, its owner included", () => {
    expect(canLockPage({ ...page, managedBy: "bot", isOwner: true })).toBe(false);
    expect(canLockPage({ ...page, managedBy: "bot", isProjectAdmin: true })).toBe(true);
  });

  it("never unlocks a snapshot", () => {
    expect(canLockPage({ ...page, frozenAt: "2026-12-03T10:00:00Z", isOwner: true, isProjectAdmin: true })).toBe(false);
  });
});
