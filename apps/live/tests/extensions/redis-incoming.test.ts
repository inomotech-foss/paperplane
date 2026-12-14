// SPDX-License-Identifier: AGPL-3.0-only

import { Hocuspocus, OutgoingMessage } from "@hocuspocus/server";
import RedisClient from "ioredis";
import * as Y from "yjs";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Redis } from "@/extensions/redis";
import { replaceDocument } from "@/lib/document-generation";

const client = vi.hoisted(() => {
  const state: { current: RedisClient | null } = { current: null };
  return state;
});
vi.mock("@/redis", () => ({ redisManager: { getClient: () => client.current } }));

client.current = new RedisClient({ lazyConnect: true, port: 1 });

/** An update for `name` as another live server publishes it: its identifier, then the Yjs message. */
const updateFromAnotherServer = (name: string, text: string) => {
  const doc = new Y.Doc();
  doc.getText("t").insert(0, text);
  const message = new OutgoingMessage(name).createSyncMessage().writeUpdate(Y.encodeStateAsUpdate(doc));
  const identifier = Buffer.from("other-server");
  return Buffer.concat([Buffer.from([identifier.length]), identifier, Buffer.from(message.toUint8Array())]);
};

describe("Redis messages from other live servers", () => {
  const releases: (() => void)[] = [];

  afterEach(() => {
    for (const release of releases.splice(0)) release();
  });

  const setUp = async () => {
    // holds a document in its unload, as the Redis extension does for a second
    const server = new Hocuspocus({
      quiet: true,
      extensions: [{ beforeUnloadDocument: () => new Promise<void>((resolve) => releases.push(resolve)) }],
    });
    const document = await server.createDocument("page", {}, "socket", { readOnly: false, isAuthenticated: true });
    const redis = new Redis();
    redis.instance = server;
    const receive = async (channel: string, data: Buffer) => {
      redis.sub.emit("messageBuffer", Buffer.from(channel), data);
      await new Promise((resolve) => setTimeout(resolve, 10));
    };
    return { server, document, receive };
  };

  it("applies an update to a document it holds", async () => {
    const { document, receive } = await setUp();

    await receive("hocuspocus:page", updateFromAnotherServer("page", "from the other server"));

    expect(document.getText("t").toString()).toBe("from the other server");
  });

  it("does not let a replaced document answer or take updates while it unloads", async () => {
    const { server, document, receive } = await setUp();
    void replaceDocument(server, document, 1);
    await vi.waitFor(() => expect(releases).toHaveLength(1));
    expect(server.documents.get("page")).toBe(document);

    await receive("hocuspocus:page", updateFromAnotherServer("page", "new generation"));

    expect(document.getText("t").toString()).toBe("");
  });

  it("does not read admin commands as document updates", async () => {
    const { receive } = await setUp();
    const rejections: unknown[] = [];
    const onRejection = (reason: unknown) => rejections.push(reason);
    process.on("unhandledRejection", onRejection);
    try {
      await receive("hocuspocus:admin", Buffer.from('{"command":"force_close"}'));
    } finally {
      process.off("unhandledRejection", onRejection);
    }

    expect(rejections).toEqual([]);
  });
});
