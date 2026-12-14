// SPDX-License-Identifier: AGPL-3.0-only

import { Hocuspocus } from "@hocuspocus/server";
import type { DirectConnection } from "@hocuspocus/server";
import * as Y from "yjs";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { TDocumentPayload } from "@plane/types";
import { Database } from "@/extensions/database";
import { isDocumentReplaced } from "@/lib/document-generation";
import { AppError } from "@/lib/errors";

vi.mock("@/redis", () => ({ redisManager: { getClient: () => null } }));

const broadcasts = vi.hoisted((): { action: string; data: Record<string, unknown> }[] => []);
vi.mock("@/utils/broadcast-message", () => ({
  broadcastMessageToPage: (
    _server: unknown,
    _page: string,
    event: { action: string; data: Record<string, unknown> }
  ) => {
    broadcasts.push(event);
    return Promise.resolve(true);
  },
}));

const api = vi.hoisted(() => {
  const state: { saved: string[]; failures: number[]; generation: number | null; generations: unknown[] } = {
    saved: [],
    failures: [],
    generation: null,
    generations: [],
  };
  return state;
});
vi.mock("@/services/page/handler", () => ({
  getPageService: () => ({
    fetchDescriptionBinary: () => Promise.resolve({ binary: new Uint8Array(), generation: api.generation }),
    fetchDetails: () => Promise.resolve({ name: "" }),
    updateDescriptionBinary: (_id: string, payload: TDocumentPayload) => {
      const failure = api.failures.shift();
      if (failure) return Promise.reject(new AppError("save failed", { statusCode: failure }));
      api.saved.push(payload.description_html ?? "");
      api.generations.push(payload.description_generation);
      return Promise.resolve();
    },
  }),
}));

const context = { documentType: "project_page", workspaceSlug: "w", projectId: "p", userId: "u", cookie: "c" };

const type = (connection: DirectConnection, text: string) =>
  connection.transact((doc) => {
    const paragraph = new Y.XmlElement("paragraph");
    paragraph.insert(0, [new Y.XmlText(text)]);
    doc.getXmlFragment("default").push([paragraph]);
  });

const openPage = (server: Hocuspocus) => server.openDirectConnection("page", context);

describe("page saves after a failed save", () => {
  afterEach(() => {
    api.saved.length = 0;
    api.failures.length = 0;
    api.generation = null;
    api.generations.length = 0;
    broadcasts.length = 0;
  });

  it("tells clients who saved the page", async () => {
    const server = new Hocuspocus({ quiet: true, debounce: 20, maxDebounce: 100, extensions: [new Database()] });
    const connection = await openPage(server);
    await type(connection, "edited");
    await vi.waitFor(() => expect(api.saved.at(-1)).toContain("edited"));
    await vi.waitFor(() =>
      expect(broadcasts.at(-1)).toMatchObject({ action: "property_updated", data: { updated_by: "u" } })
    );
    await connection.disconnect();
  });

  it("retries a save that failed with a server error", async () => {
    const server = new Hocuspocus({ quiet: true, debounce: 20, maxDebounce: 100, extensions: [new Database()] });
    const connection = await openPage(server);
    api.failures.push(502);
    await type(connection, "kept after a 502");
    await connection.disconnect();
    await vi.waitFor(() => expect(api.saved.at(-1)).toContain("kept after a 502"));
    await vi.waitFor(() => expect(server.documents.has("page")).toBe(false));
  });

  it("keeps saving later edits after a rejected save", async () => {
    const server = new Hocuspocus({ quiet: true, debounce: 20, maxDebounce: 100, extensions: [new Database()] });
    const connection = await openPage(server);
    api.failures.push(403);
    await type(connection, "rejected");
    await vi.waitFor(() => expect(api.failures).toHaveLength(0));
    await type(connection, "saved later");
    await connection.disconnect();
    await vi.waitFor(() => expect(api.saved.at(-1)).toContain("saved later"));
    await vi.waitFor(() => expect(server.documents.has("page")).toBe(false));
  });

  it("drops the page unsaved when the API refuses it as replaced outside the editor", async () => {
    const server = new Hocuspocus({ quiet: true, debounce: 20, maxDebounce: 100, extensions: [new Database()] });
    const connection = await openPage(server);
    const document = server.documents.get("page");
    if (!document) throw new Error("The page is not loaded");
    api.failures.push(409);
    await type(connection, "old body");
    await vi.waitFor(() => expect(isDocumentReplaced(document)).toBe(true));

    // later edits to the old body are never saved, and nobody is told the save failed
    await type(connection, "typed into the old body");
    await connection.disconnect();
    await vi.waitFor(() => expect(server.documents.has("page")).toBe(false));
    expect(api.saved.join()).not.toContain("old body");
    expect(broadcasts.filter((event) => event.action === "error")).toEqual([]);
  });

  it("sends the generation the page was loaded with", async () => {
    const server = new Hocuspocus({ quiet: true, debounce: 20, maxDebounce: 100, extensions: [new Database()] });
    api.generation = 4;
    const connection = await openPage(server);
    await type(connection, "edited");
    await vi.waitFor(() => expect(api.generations.at(-1)).toBe(4));
    await connection.disconnect();
  });
});
