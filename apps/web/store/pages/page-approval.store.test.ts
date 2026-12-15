/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { beforeEach, describe, expect, it, vi } from "vitest";

const service = vi.hoisted(() => ({
  getStatus: vi.fn(),
  listEvents: vi.fn(),
  submit: vi.fn(),
  approve: vi.fn(),
  reject: vi.fn(),
  setReviewDate: vi.fn(),
}));

vi.mock("@/services/page", () => ({
  PageApprovalService: vi.fn(function PageApprovalService() {
    return service;
  }),
}));

const { PageApprovalStore } = await import("./page-approval.store");

const status = (overrides: Record<string, unknown> = {}) => ({
  enabled: true,
  status: "approved",
  revision: 1,
  approved_version: "v1",
  in_force_version: "v1",
  in_force_kind: "approved",
  ...overrides,
});

describe("PageApprovalStore", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    service.listEvents.mockResolvedValue([]);
  });

  it("loads the status of its own page", async () => {
    service.getStatus.mockResolvedValue(status());
    const store = new PageApprovalStore("acme", "project", "page");

    await store.fetch();

    expect(service.getStatus).toHaveBeenCalledWith("acme", "project", "page");
    expect(store.isEnabled).toBe(true);
  });

  it("takes the status an action returns and refreshes the log", async () => {
    service.approve.mockResolvedValue(status({ revision: 2 }));
    service.listEvents.mockResolvedValue([{ id: "e", action: "approved" }]);
    const store = new PageApprovalStore("acme", "project", "page");

    await store.approve("Fine", "2027-01-01");

    expect(service.approve).toHaveBeenCalledWith("acme", "project", "page", {
      comment: "Fine",
      next_review_date: "2027-01-01",
      editorial: false,
    });
    expect(store.status?.revision).toBe(2);
    expect(store.events).toHaveLength(1);
  });

  it("passes an editorial approval on, so confirmations carry over", async () => {
    service.approve.mockResolvedValue(status({ revision: 3 }));
    const store = new PageApprovalStore("acme", "project", "page");

    await store.approve("Typo", null, true);

    expect(service.approve).toHaveBeenCalledWith("acme", "project", "page", {
      comment: "Typo",
      next_review_date: null,
      editorial: true,
    });
  });

  it("switches between the approved version and the draft", async () => {
    service.getStatus.mockResolvedValue(status());
    const store = new PageApprovalStore("acme", "project", "page");
    await store.fetch();

    expect(store.showsApproved(true)).toBe(false);
    store.setViewMode("approved");
    expect(store.showsApproved(true)).toBe(true);
  });

  it("shows readers a baseline as the version in force", async () => {
    service.getStatus.mockResolvedValue(
      status({
        status: "baseline",
        revision: 0,
        approved_version: null,
        in_force_version: "b1",
        in_force_kind: "baseline",
      })
    );
    const store = new PageApprovalStore("acme", "project", "page");
    await store.fetch();

    expect(store.showsApproved(false)).toBe(true);
    expect(store.showsApproved(true)).toBe(false);
  });

  it("refuses to call the API without a page", async () => {
    const store = new PageApprovalStore("acme", undefined, "page");

    await expect(store.submit("")).rejects.toThrow("Missing required fields.");
    expect(service.submit).not.toHaveBeenCalled();
  });

  it("remembers that the status could not be loaded", async () => {
    service.getStatus.mockRejectedValue(new Error("offline"));
    const store = new PageApprovalStore("acme", "project", "page");

    await expect(store.fetch()).rejects.toThrow("offline");
    expect(store.loadFailed).toBe(true);
  });
});
