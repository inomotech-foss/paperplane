// SPDX-License-Identifier: AGPL-3.0-only
// See the LICENSE file for details.

import { once } from "node:events";
import type { AddressInfo } from "node:net";
import { HocuspocusProvider } from "@hocuspocus/provider";
import { Hocuspocus } from "@hocuspocus/server";
import type { Extension } from "@hocuspocus/server";
import RedisClient from "ioredis";
import { WebSocketServer } from "ws";
import * as Y from "yjs";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import {
  DOCUMENT_GENERATION_MESSAGE,
  DOCUMENT_REPLACED_MESSAGE,
  declaredDocumentGeneration,
  readDocumentGenerationMessage,
  setDocumentGeneration,
} from "@plane/editor/lib";
import { getAllDocumentFormatsFromDocumentEditorBinaryData } from "@plane/editor/server";
import type { TDocumentPayload } from "@plane/types";
import { ContentEvents } from "@/extensions/content-events";
import { Database } from "@/extensions/database";
import { Redis } from "@/extensions/redis";
import { onAuthenticate } from "@/lib/auth";
import { CONTENT_CHANNEL, applyContentEvent } from "@/lib/content-events";
import { drainCollaborationServer } from "@/lib/drain-server";
import { AppError } from "@/lib/errors";
import { PAGE, PROJECT, WORKSPACE, startFakeApi } from "../helpers/fake-api";
import type { FakeApi } from "../helpers/fake-api";

const env = vi.hoisted(() => ({ API_BASE_URL: "http://unused.test" }));
vi.mock("@/env", () => ({ env }));

const redisState = vi.hoisted(() => {
  const state: { client: RedisClient | null } = { client: null };
  return state;
});
vi.mock("@/redis", () => ({ redisManager: { getClient: () => redisState.client } }));

/** The stored page as the API holds it. Like the description endpoint, it refuses a save of an older generation. */
const page = vi.hoisted(() => {
  const state: {
    html: string;
    binary: Uint8Array | null;
    generation: number;
    saves: { html: string; generation: number | undefined }[];
  } = { html: "<p></p>", binary: null, generation: 0, saves: [] };
  return state;
});
vi.mock("@/services/page/handler", () => ({
  getPageService: () => ({
    fetchDescriptionBinary: () =>
      Promise.resolve({ binary: page.binary ?? new Uint8Array(), generation: page.generation }),
    fetchDetails: () => Promise.resolve({ name: "Policy", description_html: page.html }),
    updateDescriptionBinary: (_id: string, payload: TDocumentPayload) => {
      const generation = payload.description_generation;
      if (generation !== undefined && generation !== page.generation) {
        return Promise.reject(new AppError("PAGE_DESCRIPTION_REPLACED", { statusCode: 409 }));
      }
      page.saves.push({ html: payload.description_html, generation });
      page.binary = Buffer.from(payload.description_binary, "base64");
      page.html = payload.description_html;
      return Promise.resolve();
    },
  }),
}));

/** A body written outside the editor, as the public API and the data upgrades write it. Returns its event. */
const replaceBody = (html: string) => {
  page.html = html;
  page.binary = null;
  page.generation += 1;
  return JSON.stringify({ page: PAGE, generation: page.generation });
};

const body = (document: Y.Doc) =>
  getAllDocumentFormatsFromDocumentEditorBinaryData(Y.encodeStateAsUpdate(document), true).contentHTML;

const write = (document: Y.Doc, text: string) => {
  const paragraph = new Y.XmlElement("paragraph");
  paragraph.insert(0, [new Y.XmlText(text)]);
  document.getXmlFragment("default").push([paragraph]);
};

type Client = { provider: HocuspocusProvider; document: Y.Doc; replaced: number[]; refusals: string[] };

const portOf = (address: AddressInfo | string | null): number => {
  if (!address || typeof address === "string") throw new Error("Expected a TCP address");
  return address.port;
};

const query = new URLSearchParams({ documentType: "project_page", workspaceSlug: WORKSPACE, projectId: PROJECT });

describe("a page body replaced outside the editor", () => {
  let api: FakeApi;
  const servers: Hocuspocus[] = [];
  const sockets: WebSocketServer[] = [];
  const urls: string[] = [];
  const clients: Client[] = [];

  /** Connects like the web editor: it declares the generation of what it holds, and keeps the one it is told. */
  const connect = (document = new Y.Doc(), server = 0): Client => {
    const replaced: number[] = [];
    const refusals: string[] = [];
    const provider = new HocuspocusProvider({
      url: urls[server],
      name: PAGE,
      document,
      token: () => JSON.stringify({ id: "u1", cookie: "session=u1", generation: declaredDocumentGeneration(document) }),
      onStateless: ({ payload }) => {
        const message = readDocumentGenerationMessage(payload);
        if (message?.type === DOCUMENT_GENERATION_MESSAGE) setDocumentGeneration(document, message.generation);
        if (message?.type === DOCUMENT_REPLACED_MESSAGE) replaced.push(message.generation);
      },
      onAuthenticationFailed: ({ reason }) => refusals.push(reason),
    });
    const client: Client = { provider, document, replaced, refusals };
    clients.push(client);
    return client;
  };

  const synced = (client: Client) => vi.waitFor(() => expect(client.provider.isSynced).toBe(true));
  const disconnect = (client: Client) => {
    client.provider.destroy();
    clients.splice(clients.indexOf(client), 1);
  };
  const unloaded = () =>
    vi.waitFor(() => expect(servers.some((server) => server.documents.has(PAGE))).toBe(false), { timeout: 5_000 });

  const startServer = async (extensions: Extension[]) => {
    const server = new Hocuspocus({ quiet: true, onAuthenticate, debounce: 20, maxDebounce: 100, extensions });
    servers.push(server);
    const socket = new WebSocketServer({ host: "127.0.0.1", port: 0 });
    socket.on("connection", (ws, request) => server.handleConnection(ws, request));
    sockets.push(socket);
    await once(socket, "listening");
    urls.push(`ws://127.0.0.1:${portOf(socket.address())}/?${query.toString()}`);
    return server;
  };

  beforeAll(async () => {
    api = await startFakeApi();
    env.API_BASE_URL = api.baseURL;
    api.users.set("session=u1", { id: "u1", access: "edit" });
    await startServer([new Database(), new ContentEvents(() => null)]);
  });

  afterEach(async () => {
    for (const client of clients.splice(0)) client.provider.destroy();
    await unloaded();
  });

  afterAll(async () => {
    await Promise.all(servers.map((server) => drainCollaborationServer(server, 10_000)));
    for (const socket of sockets) for (const client of socket.clients) client.terminate();
    await Promise.all(sockets.map((socket) => new Promise<void>((resolve) => socket.close(() => resolve()))));
    await api.close();
  });

  // the API reports the page's generation to live
  beforeEach(() => {
    api.generation = page.generation;
  });
  const replace = (html: string) => {
    const event = replaceBody(html);
    api.generation = page.generation;
    return event;
  };

  const openAndEdit = async (text: string, server = 0) => {
    page.html = "<p>Old body</p>";
    page.binary = null;
    page.saves.length = 0;
    const editor = connect(new Y.Doc(), server);
    await synced(editor);
    write(editor.document, text);
    await vi.waitFor(() => expect(page.html).toContain(text));
    return editor;
  };

  it("does not let a browser's copy of the old body back in, and loads the new body for it", async () => {
    // Someone edited the page earlier. Their browser keeps the document (IndexedDB) with the generation it had.
    const earlier = await openAndEdit("Edited in the browser");
    await vi.waitFor(() => expect(declaredDocumentGeneration(earlier.document)).toBe(page.generation));
    const kept = new Y.Doc();
    Y.applyUpdate(kept, Y.encodeStateAsUpdate(earlier.document));
    setDocumentGeneration(kept, page.generation);
    disconnect(earlier);
    await unloaded();

    // The API replaces the body while nobody has the page open.
    replace("<p>Restored through the API</p>");
    page.saves.length = 0;

    // The same person opens the page again: their copy is refused before any of it is applied ...
    const stale = connect(kept);
    await vi.waitFor(() => expect(stale.refusals).toEqual(["document-replaced"]));
    disconnect(stale);

    // ... and the editor starts over with an empty document, which gets the new body only.
    const fresh = connect();
    await synced(fresh);
    await vi.waitFor(() => expect(body(fresh.document)).toContain("Restored through the API"));
    expect(body(fresh.document)).not.toContain("Old body");
    expect(body(fresh.document)).not.toContain("Edited in the browser");
    write(fresh.document, "Typed after the restore");
    await vi.waitFor(() => expect(page.html).toContain("Typed after the restore"));
    expect(page.html).not.toContain("Edited in the browser");
    expect(page.saves.every((save) => save.generation === page.generation)).toBe(true);
  });

  it("drops a page that is open while its body is replaced, without saving the old body", async () => {
    const editor = await openAndEdit("Typed before the replace");
    // a save of the old body is pending when the replace lands
    write(editor.document, "Typed just before the replace");
    const event = replace("<p>Written by a data upgrade</p>");
    const savesBefore = page.saves.length;

    await expect(applyContentEvent(servers[0], event)).resolves.toBe(true);

    await vi.waitFor(() => expect(editor.replaced).toEqual([page.generation]));
    await unloaded();
    expect(page.saves).toHaveLength(savesBefore);
    expect(page.html).toBe("<p>Written by a data upgrade</p>");

    const reopened = connect();
    await synced(reopened);
    await vi.waitFor(() => expect(body(reopened.document)).toContain("Written by a data upgrade"));
    expect(body(reopened.document)).not.toContain("Typed before the replace");
  });

  it("drops an open page whose save is refused, when the event did not reach this server", async () => {
    const editor = await openAndEdit("Typed before the replace");
    replace("<p>Written while the event was lost</p>");

    write(editor.document, "Typed after the replace");

    await vi.waitFor(() => expect(editor.replaced).toEqual([page.generation]));
    await unloaded();
    expect(page.html).toBe("<p>Written while the event was lost</p>");
  });

  it("drops a stale open page before a new editor joins it", async () => {
    const editor = await openAndEdit("Typed before the replace");
    // the event is lost and nobody saves, so only the next connection finds out
    replace("<p>Written while the event was lost</p>");

    const next = connect();
    await synced(next);

    await vi.waitFor(() => expect(editor.replaced).toEqual([page.generation]));
    await vi.waitFor(() => expect(body(next.document)).toContain("Written while the event was lost"));
    expect(body(next.document)).not.toContain("Typed before the replace");
  });

  it("ignores a malformed event, a page it does not hold, and an event no newer than the open page", async () => {
    const server = servers[0];
    await expect(applyContentEvent(server, "not json")).resolves.toBe(false);
    await expect(applyContentEvent(server, JSON.stringify({ page: PAGE }))).resolves.toBe(false);
    await expect(applyContentEvent(server, JSON.stringify({ page: PAGE, generation: 99 }))).resolves.toBe(false);

    const editor = await openAndEdit("Kept");
    const event = JSON.stringify({ page: PAGE.toUpperCase(), generation: page.generation });
    await expect(applyContentEvent(server, event)).resolves.toBe(false);
    expect(editor.replaced).toEqual([]);
    expect(server.documents.has(PAGE)).toBe(true);
  });

  it("starts without Redis", async () => {
    const extension = new ContentEvents(() => null);
    const server = new Hocuspocus({ quiet: true });

    await expect(
      extension.onConfigure({ instance: server, configuration: server.configuration, version: "" })
    ).resolves.toBeUndefined();
    await extension.onDestroy();
  });

  const REDIS_URL = process.env.TEST_REDIS_URL;

  describe.skipIf(!REDIS_URL)("across two live servers", () => {
    let publisher: RedisClient;
    const extensions: ContentEvents[] = [];
    const withRedis = () => {
      const content = new ContentEvents();
      extensions.push(content);
      return [new Redis(), new Database(), content];
    };

    beforeAll(async () => {
      redisState.client = new RedisClient(`${REDIS_URL}/4`);
      publisher = new RedisClient(`${REDIS_URL}/4`);
      await Promise.all([once(redisState.client, "ready"), once(publisher, "ready")]);
      await startServer(withRedis());
      await startServer(withRedis());
    });

    afterAll(async () => {
      await Promise.all(extensions.map((extension) => extension.onDestroy()));
      await redisState.client?.flushdb();
      redisState.client?.disconnect();
      redisState.client = null;
      publisher.disconnect();
    });

    it("drops the page on both servers, and the new body is not merged with the old one", async () => {
      const first = await openAndEdit("Typed on the first server", 1);
      const second = connect(new Y.Doc(), 2);
      await synced(second);
      await vi.waitFor(() => expect(body(second.document)).toContain("Typed on the first server"));

      await publisher.publish(CONTENT_CHANNEL, replace("<h2>Scope</h2><p>Revised by the API</p>"));

      await vi.waitFor(() => expect([first.replaced, second.replaced]).toEqual([[page.generation], [page.generation]]));
      await unloaded();

      const reopened = [connect(new Y.Doc(), 1), connect(new Y.Doc(), 2)];
      await Promise.all(reopened.map(synced));
      await vi.waitFor(() =>
        expect(reopened.map((client) => body(client.document).includes("Revised by the API"))).toEqual([true, true])
      );
      const bodies = reopened.map((client) => body(client.document));
      expect(bodies.map((text) => text.split("Revised by the API").length)).toEqual([2, 2]);
      expect(bodies.join()).not.toContain("Typed on the first server");
    });
  });
});
