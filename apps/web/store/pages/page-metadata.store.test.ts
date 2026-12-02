/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { beforeEach, describe, expect, it, vi } from "vitest";

const service = vi.hoisted(() => ({ get: vi.fn(), update: vi.fn() }));

vi.mock("@/services/page", () => ({
  PageMetadataService: vi.fn(function PageMetadataService() {
    return service;
  }),
}));

const { PageMetadataStore } = await import("./page-metadata.store");

const metadata = { owner: null, classification: { code: "internal", label: "Internal" } };

describe("PageMetadataStore", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("loads the metadata of its own page", async () => {
    service.get.mockResolvedValue(metadata);
    const store = new PageMetadataStore("acme", "project", "page");

    await store.fetch();

    expect(service.get).toHaveBeenCalledWith("acme", "project", "page");
    expect(store.metadata).toEqual(metadata);
  });

  it("refreshes the approval status after a change, since metadata is content", async () => {
    service.update.mockResolvedValue(metadata);
    const onChanged = vi.fn().mockResolvedValue(undefined);
    const store = new PageMetadataStore("acme", "project", "page", onChanged);

    await store.update({ classification: "internal" });

    expect(service.update).toHaveBeenCalledWith("acme", "project", "page", { classification: "internal" });
    expect(store.metadata).toEqual(metadata);
    expect(onChanged).toHaveBeenCalledOnce();
  });

  it("marks a failed load", async () => {
    service.get.mockRejectedValue(new Error("offline"));
    const store = new PageMetadataStore("acme", "project", "page");

    await expect(store.fetch()).rejects.toThrow("offline");
    expect(store.loadFailed).toBe(true);
  });
});
