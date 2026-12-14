/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as Y from "yjs";

import { STORED_PAGE_ORIGIN } from "@/helpers/yjs-utils";
import { useYjsSetup } from "@/hooks/use-yjs-setup";
import type { CollaborationState } from "@/types/collaboration";

type TCloseHandler = (event: { event?: { code?: number } }) => void;
type TUnsyncedHandler = (data: { number: number }) => void;
type TConfig = {
  document?: Y.Doc;
  token?: () => Promise<string>;
  onAuthenticationFailed?: (data: { reason: string }) => void;
  onAuthenticated?: () => void;
  onConnect?: () => void;
  onStateless?: (data: { payload: string }) => void;
  onSynced?: () => void;
};

const socket: { readyState: number; close: () => void } = { readyState: WebSocket.OPEN, close: vi.fn() };
const websocketProvider = {
  shouldConnect: true,
  webSocket: socket,
  disconnect: vi.fn(() => {
    websocketProvider.shouldConnect = false;
  }),
  connect: vi.fn(),
};
let config: TConfig = {};
let closeHandler: TCloseHandler | null = null;
let unsyncedHandler: TUnsyncedHandler | null = null;
const providerState = { document: new Y.Doc(), hasUnsyncedChanges: false, created: 0, destroyed: 0 };

vi.mock("@hocuspocus/provider", () => ({
  HocuspocusProvider: class {
    document: Y.Doc;
    configuration = { websocketProvider };
    constructor(options: TConfig) {
      config = options;
      this.document = options.document ?? new Y.Doc();
      providerState.document = this.document;
      providerState.created++;
    }
    get hasUnsyncedChanges() {
      return providerState.hasUnsyncedChanges;
    }
    on(event: string, handler: TCloseHandler & TUnsyncedHandler) {
      if (event === "close") closeHandler = handler;
      if (event === "unsyncedChanges") unsyncedHandler = handler;
    }
    off() {}
    destroy() {
      providerState.destroyed++;
    }
  },
}));

// The local copies in IndexedDB, by page: their stored values and whether they were cleared
const localCopies = vi.hoisted(() => ({
  values: new Map<string, unknown>(),
  cleared: 0,
  created: 0,
}));

vi.mock("y-indexeddb", () => ({
  IndexeddbPersistence: class {
    doc: Y.Doc;
    whenSynced: Promise<unknown>;
    constructor(_name: string, doc: Y.Doc) {
      this.doc = doc;
      this.whenSynced = Promise.resolve(this);
      localCopies.created++;
    }
    on() {}
    off() {}
    destroy() {
      return Promise.resolve();
    }
    get(key: string) {
      return Promise.resolve(localCopies.values.get(key));
    }
    set(key: string, value: unknown) {
      localCopies.values.set(key, value);
      return Promise.resolve(value);
    }
    clearData() {
      localCopies.cleared++;
      localCopies.values.clear();
      return Promise.resolve();
    }
  },
}));

let states: CollaborationState[] = [];

const Harness = ({ docId = "doc" }: { docId?: string }) => {
  useYjsSetup({
    docId,
    serverUrl: "ws://live",
    authToken: JSON.stringify({ id: "u", cookie: "c" }),
    onStateChange: (state) => states.push(state),
  });
  return null;
};

const lastStage = () => states[states.length - 1]?.stage;
const lastState = () => states[states.length - 1];
const typeLocally = () => providerState.document.getText("t").insert(0, "x");

const dropSocket = () => {
  socket.readyState = WebSocket.CLOSED;
  closeHandler?.({ event: { code: 1006 } });
};

describe("useYjsSetup server close", () => {
  let root: ReturnType<typeof createRoot>;

  beforeEach(async () => {
    Reflect.set(globalThis, "IS_REACT_ACT_ENVIRONMENT", true);
    states = [];
    websocketProvider.shouldConnect = true;
    socket.readyState = WebSocket.OPEN;
    vi.clearAllMocks();
    root = createRoot(document.createElement("div"));
    await act(async () => root.render(createElement(Harness)));
  });

  afterEach(() => {
    act(() => root.unmount());
  });

  it("stops on a forced close announced by the server", () => {
    act(() => {
      config.onStateless?.({
        payload: JSON.stringify({ type: "force_close", code: 4001, reason: "document_too_large" }),
      });
      closeHandler?.({ event: { code: 1000 } });
      // the socket close caused by pausing the provider
      closeHandler?.({ event: { code: 1005 } });
    });

    expect(lastStage()).toEqual({
      kind: "disconnected",
      error: { type: "forced-close", code: 4001, message: "Server forced connection close" },
    });
    expect(websocketProvider.disconnect).toHaveBeenCalled();
  });

  it("reconnects when the server closes the document but not the socket", () => {
    act(() => {
      closeHandler?.({ event: { code: 1000 } });
    });

    expect(socket.close).toHaveBeenCalled();
    expect(websocketProvider.disconnect).not.toHaveBeenCalled();
    expect(lastStage()?.kind).not.toBe("disconnected");
  });

  it("ignores other stateless messages", () => {
    act(() => {
      config.onStateless?.({ payload: "not json" });
      config.onStateless?.({ payload: JSON.stringify({ type: "title" }) });
      closeHandler?.({ event: { code: 1000 } });
    });

    expect(socket.close).toHaveBeenCalled();
    expect(lastStage()?.kind).not.toBe("disconnected");
  });
});

describe("useYjsSetup sync watchdog", () => {
  let root: ReturnType<typeof createRoot>;

  beforeEach(async () => {
    vi.useFakeTimers();
    Reflect.set(globalThis, "IS_REACT_ACT_ENVIRONMENT", true);
    states = [];
    websocketProvider.shouldConnect = true;
    socket.readyState = WebSocket.OPEN;
    vi.clearAllMocks();
    root = createRoot(document.createElement("div"));
    await act(async () => root.render(createElement(Harness)));
  });

  afterEach(() => {
    act(() => root.unmount());
    vi.useRealTimers();
  });

  it("reports a sync timeout and keeps reconnecting until a sync succeeds", () => {
    act(() => config.onConnect?.());
    expect(lastStage()).toEqual({ kind: "awaiting-sync" });

    // a slow authentication restarts the clock for the load
    act(() => vi.advanceTimersByTime(29_000));
    act(() => config.onAuthenticated?.());
    act(() => vi.advanceTimersByTime(44_999));
    expect(lastStage()).toEqual({ kind: "awaiting-sync" });

    act(() => vi.advanceTimersByTime(1));
    expect(lastStage()).toEqual({
      kind: "disconnected",
      error: { type: "sync-timeout", message: "Not synced within 45000 ms" },
    });
    expect(socket.close).toHaveBeenCalledTimes(1);

    act(() => {
      for (let i = 0; i < 5; i++) {
        dropSocket();
        config.onConnect?.();
      }
    });
    expect(lastStage()?.kind).toBe("disconnected");
    expect(websocketProvider.disconnect).not.toHaveBeenCalled();

    act(() => config.onSynced?.());
    expect(lastStage()).toEqual({ kind: "synced" });

    act(() => vi.advanceTimersByTime(60_000));
    expect(lastStage()).toEqual({ kind: "synced" });
  });

  it("bounds an authentication that never answers", () => {
    act(() => config.onConnect?.());
    act(() => vi.advanceTimersByTime(29_999));
    expect(lastStage()).toEqual({ kind: "awaiting-sync" });

    act(() => vi.advanceTimersByTime(1));
    expect(lastStage()).toEqual({
      kind: "disconnected",
      error: { type: "sync-timeout", message: "Not authenticated within 30000 ms" },
    });
    expect(socket.close).toHaveBeenCalledTimes(1);
  });

  it("keeps reconnecting when the server gives up loading the document", () => {
    act(() => {
      config.onConnect?.();
      config.onAuthenticationFailed?.({ reason: "document-load-timeout" });
    });

    expect(lastStage()).toEqual({
      kind: "disconnected",
      error: { type: "sync-timeout", message: "The server could not load the document" },
    });
    expect(socket.close).toHaveBeenCalledTimes(1);

    act(() => {
      dropSocket();
      config.onConnect?.();
      config.onSynced?.();
    });
    expect(lastStage()).toEqual({ kind: "synced" });
  });

  it("stops on a real authentication failure", () => {
    act(() => {
      config.onConnect?.();
      config.onAuthenticationFailed?.({ reason: "permission-denied" });
    });
    act(() => vi.advanceTimersByTime(60_000));

    expect(lastStage()).toEqual({
      kind: "disconnected",
      error: { type: "auth-failed", message: "Authentication failed" },
    });
    expect(socket.close).not.toHaveBeenCalled();
  });

  it("does not time out once synced", () => {
    act(() => {
      config.onConnect?.();
      config.onSynced?.();
    });
    act(() => vi.advanceTimersByTime(60_000));

    expect(lastStage()).toEqual({ kind: "synced" });
    expect(socket.close).not.toHaveBeenCalled();
  });

  it("reports a socket dropped between authentication and sync as a sync timeout", () => {
    act(() => {
      for (let i = 0; i < 5; i++) {
        config.onConnect?.();
        config.onAuthenticated?.();
        dropSocket();
      }
    });

    expect(lastStage()).toEqual({
      kind: "disconnected",
      error: { type: "sync-timeout", message: "Closed before the server synced the page" },
    });
    expect(websocketProvider.disconnect).not.toHaveBeenCalled();
  });

  it("gives up after repeated connections that never sync", () => {
    act(() => {
      for (let i = 0; i < 3; i++) {
        config.onConnect?.();
        dropSocket();
      }
    });

    expect(lastStage()).toEqual({
      kind: "disconnected",
      error: { type: "max-retries", message: "Failed to connect after 3 attempts" },
    });
    expect(websocketProvider.disconnect).toHaveBeenCalled();
  });
});

describe("useYjsSetup unsynced changes", () => {
  let root: ReturnType<typeof createRoot>;

  beforeEach(async () => {
    Reflect.set(globalThis, "IS_REACT_ACT_ENVIRONMENT", true);
    states = [];
    providerState.hasUnsyncedChanges = false;
    websocketProvider.shouldConnect = true;
    socket.readyState = WebSocket.OPEN;
    root = createRoot(document.createElement("div"));
    await act(async () => root.render(createElement(Harness)));
  });

  afterEach(() => {
    act(() => root.unmount());
  });

  it("tracks edits made while not synced until the server confirms them", () => {
    act(() => config.onConnect?.());
    act(() => typeLocally());
    expect(lastState()?.hasUnsyncedChanges).toBe(true);

    act(() => {
      config.onSynced?.();
      unsyncedHandler?.({ number: 0 });
    });
    expect(lastState()?.hasUnsyncedChanges).toBe(false);
  });

  it("ignores edits while synced unless the connection drops before they are confirmed", () => {
    act(() => {
      config.onConnect?.();
      config.onSynced?.();
    });
    act(() => typeLocally());
    expect(lastState()?.hasUnsyncedChanges).toBe(false);

    providerState.hasUnsyncedChanges = true;
    act(() => dropSocket());
    expect(lastState()?.hasUnsyncedChanges).toBe(true);
  });

  it("does not count the stored page as a local edit", () => {
    act(() => config.onConnect?.());
    const stored = new Y.Doc();
    stored.getText("t").insert(0, "stored");
    act(() => Y.applyUpdate(providerState.document, Y.encodeStateAsUpdate(stored), STORED_PAGE_ORIGIN));

    expect(lastState()?.hasUnsyncedChanges).toBe(false);
  });

  it("starts the next page without the previous page's unsynced edits", async () => {
    act(() => config.onConnect?.());
    act(() => typeLocally());
    expect(lastState()?.hasUnsyncedChanges).toBe(true);

    await act(async () => root.render(createElement(Harness, { docId: "other" })));
    act(() => config.onConnect?.());
    expect(lastState()?.hasUnsyncedChanges).toBe(false);
  });
});

/** The generation the hook declares in its token. */
const declared = async (): Promise<unknown> => {
  const token: unknown = JSON.parse((await config.token?.()) ?? "{}");
  return typeof token === "object" && token !== null && "generation" in token ? token.generation : "missing";
};

describe("useYjsSetup document generations", () => {
  let root: ReturnType<typeof createRoot>;

  beforeEach(async () => {
    Reflect.set(globalThis, "IS_REACT_ACT_ENVIRONMENT", true);
    states = [];
    localCopies.values.clear();
    localCopies.cleared = 0;
    localCopies.created = 0;
    providerState.created = 0;
    providerState.destroyed = 0;
    websocketProvider.shouldConnect = true;
    socket.readyState = WebSocket.OPEN;
    root = createRoot(document.createElement("div"));
  });

  afterEach(() => {
    act(() => root.unmount());
  });

  it("connects an empty page without a generation, and keeps the one the server reports", async () => {
    await act(async () => root.render(createElement(Harness)));
    await expect(declared()).resolves.toBeNull();

    act(() => config.onStateless?.({ payload: JSON.stringify({ type: "document_generation", generation: 3 }) }));
    typeLocally();

    await expect(declared()).resolves.toBe(3);
    expect(localCopies.values.get("document-generation")).toBe(3);
  });

  it("declares the generation of the local copy it loaded", async () => {
    localCopies.values.set("document-generation", 2);
    await act(async () => root.render(createElement(Harness)));

    await expect(declared()).resolves.toBe(2);
    const token: unknown = JSON.parse((await config.token?.()) ?? "{}");
    expect(token).toMatchObject({ id: "u", cookie: "c" });
  });

  it("declares a local copy of unknown generation as unknown, so the server never merges it", async () => {
    await act(async () => root.render(createElement(Harness)));
    typeLocally();

    await expect(declared()).resolves.toBe(-1);
  });

  it.each([
    [
      "the server reports the body as replaced",
      () => ({ payload: JSON.stringify({ type: "document_replaced", generation: 4 }) }),
    ],
  ])("discards the document and its local copy when %s", async (_case, message) => {
    await act(async () => root.render(createElement(Harness)));
    const first = providerState.document;
    typeLocally();

    await act(async () => config.onStateless?.(message()));

    expect(localCopies.cleared).toBe(1);
    expect(providerState.destroyed).toBeGreaterThanOrEqual(1);
    expect(providerState.created).toBe(2);
    expect(providerState.document).not.toBe(first);
    expect(providerState.document.store.clients.size).toBe(0);
    await expect(declared()).resolves.toBeNull();
  });

  it("discards the document and its local copy when the server refuses a replaced generation", async () => {
    localCopies.values.set("document-generation", 1);
    await act(async () => root.render(createElement(Harness)));
    typeLocally();

    await act(async () => config.onAuthenticationFailed?.({ reason: "document-replaced" }));

    expect(localCopies.cleared).toBe(1);
    expect(providerState.created).toBe(2);
    await expect(declared()).resolves.toBeNull();
    // a refusal for this reason is not an authentication failure the page shows
    expect(lastStage()?.kind).not.toBe("disconnected");
  });
});
