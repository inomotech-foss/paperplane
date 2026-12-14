/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, renderHook } from "@testing-library/react";
import { ApiError } from "@plane/services";
import type { CollaborationState } from "@plane/editor";
import type { TDocumentPayload, TStoredPageDescription } from "@plane/types";
import { usePageFallback } from "./use-page-fallback";

const seed = vi.hoisted(() => vi.fn((_html: string, _title?: string) => new Uint8Array([1])));
const hasChangesBeyond = vi.hoisted(() => vi.fn((_update: Uint8Array, _base: Uint8Array) => true));

vi.mock("@plane/editor", () => ({
  convertBinaryDataToBase64String: () => "base64",
  getBinaryDataFromDocumentEditorHTMLString: seed,
  hasChangesBeyond,
}));

const AUTO_SAVE_MS = 30_000;

const disconnected: CollaborationState = {
  stage: { kind: "disconnected", error: { type: "max-retries", message: "down" } },
  isServerSynced: false,
  isServerDisconnected: true,
  hasUnsyncedChanges: true,
};
const connected: CollaborationState = {
  stage: { kind: "synced" },
  isServerSynced: true,
  isServerDisconnected: false,
  hasUnsyncedChanges: false,
};
const syncTimeout: CollaborationState = {
  stage: { kind: "disconnected", error: { type: "sync-timeout", message: "slow" } },
  isServerSynced: false,
  isServerDisconnected: true,
  hasUnsyncedChanges: true,
};

const httpError = (status: number) => new ApiError(new Response(null, { status }), {});

/** The stored page: its binary, of `bytes` bytes, and its generation. */
const stored = (bytes = 0, generation: number | null = null): TStoredPageDescription => ({
  binary: new ArrayBuffer(bytes),
  generation,
});

const createEditor = () => {
  const state: { isEmpty: boolean; generation: number | null } = { isEmpty: true, generation: null };
  const editor = {
    state,
    getDocument: vi.fn(() => ({ binary: new Uint8Array([2]), html: "<p>x</p>", json: {} })),
    getProviderDocumentGeneration: vi.fn(() => state.generation),
    isProviderDocumentEmpty: vi.fn(() => state.isEmpty),
    setProviderDocument: vi.fn((_value: Uint8Array, generation?: number | null) => {
      if (state.isEmpty && state.generation === null && generation != null) state.generation = generation;
      state.isEmpty = false;
    }),
  };
  return editor;
};

type TSetup = {
  isContentEditable?: boolean;
  fetchPageDescription?: () => Promise<TStoredPageDescription>;
  updatePageDescription?: (data: TDocumentPayload) => Promise<void>;
};

const setup = ({
  isContentEditable = true,
  fetchPageDescription = vi.fn(async () => stored()),
  updatePageDescription = vi.fn(async () => {}),
}: TSetup = {}) => {
  const editor = createEditor();
  const editorRef = { current: editor };
  const props = (collaborationState: CollaborationState, html = "<p>x</p>") => ({
    editorRef,
    // Fresh identities on every render, like a re-rendering observer.
    fetchPageDescription: () => fetchPageDescription(),
    updatePageDescription: (data: TDocumentPayload) => updatePageDescription(data),
    collaborationState,
    page: { description_html: html, name: "Page", isContentEditable },
  });
  const hook = renderHook((p: ReturnType<typeof props>) => usePageFallback(p), {
    initialProps: props(disconnected),
  });
  return { editor, fetchPageDescription, updatePageDescription, props, ...hook };
};

const flush = () => act(async () => {});

beforeEach(() => {
  vi.useFakeTimers();
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.spyOn(console, "error").mockImplementation(() => {});
  seed.mockClear();
  hasChangesBeyond.mockReset();
  hasChangesBeyond.mockReturnValue(true);
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("usePageFallback", () => {
  it("does not loop when the PATCH is rejected", async () => {
    const updatePageDescription = vi.fn(async (_data: TDocumentPayload): Promise<void> => {
      throw httpError(400);
    });
    const { fetchPageDescription, props, rerender } = setup({ updatePageDescription });
    await flush();

    for (let i = 0; i < 10; i++) {
      rerender(props(disconnected, `<p>${i}</p>`));
    }
    await flush();
    await act(() => vi.advanceTimersByTimeAsync(AUTO_SAVE_MS * 3));

    expect(fetchPageDescription).toHaveBeenCalledTimes(1);
    expect(updatePageDescription).toHaveBeenCalledTimes(1);
  });

  it("loads a locked page read-only without a PATCH", async () => {
    const { editor, fetchPageDescription, updatePageDescription } = setup({ isContentEditable: false });
    await flush();
    await act(() => vi.advanceTimersByTimeAsync(AUTO_SAVE_MS));

    expect(fetchPageDescription).toHaveBeenCalled();
    expect(editor.setProviderDocument).toHaveBeenCalledTimes(1);
    expect(updatePageDescription).not.toHaveBeenCalled();
  });

  it("seeds the doc from HTML only once", async () => {
    const { editor, fetchPageDescription } = setup();
    await flush();
    await act(() => vi.advanceTimersByTimeAsync(AUTO_SAVE_MS * 3));

    expect(fetchPageDescription).toHaveBeenCalledTimes(4);
    expect(seed).toHaveBeenCalledTimes(1);
    expect(editor.setProviderDocument).toHaveBeenCalledTimes(1);
  });

  it("merges a server binary instead of seeding", async () => {
    const { editor } = setup({ fetchPageDescription: vi.fn(async () => stored(4)) });
    await flush();

    expect(seed).not.toHaveBeenCalled();
    expect(editor.setProviderDocument).toHaveBeenCalledWith(new Uint8Array(4), null);
  });

  it("does not save over live edits while a sync timeout reconnects", async () => {
    const fetchPageDescription = vi.fn(async () => stored());
    const updatePageDescription = vi.fn(async (_data: TDocumentPayload) => {});
    const { props, rerender } = setup({ fetchPageDescription, updatePageDescription });
    rerender(props(connected));
    await flush();
    fetchPageDescription.mockClear();
    updatePageDescription.mockClear();

    rerender(props(syncTimeout));
    await flush();
    await act(() => vi.advanceTimersByTimeAsync(AUTO_SAVE_MS * 3));

    expect(fetchPageDescription).not.toHaveBeenCalled();
    expect(updatePageDescription).not.toHaveBeenCalled();
  });

  it("shows the stored page without saving when a sync timeout hits an empty doc", async () => {
    const { editor, fetchPageDescription, updatePageDescription, props, rerender } = setup({
      fetchPageDescription: vi.fn(async () => stored(4)),
    });
    rerender(props(connected));
    await flush();
    vi.mocked(fetchPageDescription).mockClear();
    vi.mocked(updatePageDescription).mockClear();
    editor.setProviderDocument.mockClear();
    editor.isProviderDocumentEmpty.mockReturnValueOnce(true).mockReturnValueOnce(true);

    rerender(props(syncTimeout));
    await flush();
    await act(() => vi.advanceTimersByTimeAsync(AUTO_SAVE_MS * 3));

    expect(fetchPageDescription).toHaveBeenCalledTimes(1);
    expect(editor.setProviderDocument).toHaveBeenCalledWith(new Uint8Array(4), null);
    expect(seed).not.toHaveBeenCalled();
    expect(updatePageDescription).not.toHaveBeenCalled();
  });

  it("skips the save when the stored page already has every change", async () => {
    hasChangesBeyond.mockReturnValue(false);
    const { editor, updatePageDescription } = setup({ fetchPageDescription: vi.fn(async () => stored(4)) });
    await flush();

    expect(editor.setProviderDocument).toHaveBeenCalledWith(new Uint8Array(4), null);
    expect(hasChangesBeyond).toHaveBeenCalledWith(new Uint8Array([2]), new Uint8Array(4));
    expect(updatePageDescription).not.toHaveBeenCalled();
  });

  it("never overlaps runs", async () => {
    const fetchPageDescription = vi.fn(() => new Promise<TStoredPageDescription>(() => {}));
    setup({ fetchPageDescription });
    await flush();
    await act(() => vi.advanceTimersByTimeAsync(AUTO_SAVE_MS * 3));

    expect(fetchPageDescription).toHaveBeenCalledTimes(1);
  });

  it("backs off after a server error", async () => {
    const updatePageDescription = vi.fn(async (_data: TDocumentPayload): Promise<void> => {
      throw httpError(503);
    });
    setup({ updatePageDescription });
    await flush();

    await act(() => vi.advanceTimersByTimeAsync(AUTO_SAVE_MS));
    expect(updatePageDescription).toHaveBeenCalledTimes(1);

    await act(() => vi.advanceTimersByTimeAsync(AUTO_SAVE_MS));
    expect(updatePageDescription).toHaveBeenCalledTimes(2);
  });

  it("recovers when the connection comes back", async () => {
    const updatePageDescription = vi.fn(async (_data: TDocumentPayload): Promise<void> => {
      throw httpError(400);
    });
    const { fetchPageDescription, props, rerender } = setup({ updatePageDescription });
    await flush();

    rerender(props(connected));
    await act(() => vi.advanceTimersByTimeAsync(AUTO_SAVE_MS * 2));
    expect(fetchPageDescription).toHaveBeenCalledTimes(1);

    updatePageDescription.mockResolvedValue(undefined);
    rerender(props(disconnected));
    await flush();
    await act(() => vi.advanceTimersByTimeAsync(AUTO_SAVE_MS));

    expect(fetchPageDescription).toHaveBeenCalledTimes(3);
    expect(updatePageDescription).toHaveBeenCalledTimes(3);
  });

  it("does not merge or save a document of a replaced generation", async () => {
    const { editor, updatePageDescription } = setup({ fetchPageDescription: vi.fn(async () => stored(4, 3)) });
    editor.state.isEmpty = false;
    editor.state.generation = 2;
    await flush();
    await act(() => vi.advanceTimersByTimeAsync(AUTO_SAVE_MS * 3));

    expect(editor.setProviderDocument).not.toHaveBeenCalled();
    expect(updatePageDescription).not.toHaveBeenCalled();
  });

  it("does not merge or save a document of unknown generation", async () => {
    const { editor, updatePageDescription } = setup({ fetchPageDescription: vi.fn(async () => stored(0, 3)) });
    editor.state.isEmpty = false;
    await flush();

    expect(editor.setProviderDocument).not.toHaveBeenCalled();
    expect(seed).not.toHaveBeenCalled();
    expect(updatePageDescription).not.toHaveBeenCalled();
  });

  it("saves a document of the stored generation with that generation", async () => {
    const updatePageDescription = vi.fn(async (_data: TDocumentPayload) => {});
    const { editor } = setup({ fetchPageDescription: vi.fn(async () => stored(4, 3)), updatePageDescription });
    editor.state.isEmpty = false;
    editor.state.generation = 3;
    await flush();

    expect(editor.setProviderDocument).toHaveBeenCalledWith(new Uint8Array(4), 3);
    expect(updatePageDescription).toHaveBeenCalledWith(expect.objectContaining({ description_generation: 3 }));
  });

  it("gives an empty document the generation of the stored page it loads", async () => {
    const updatePageDescription = vi.fn(async (_data: TDocumentPayload) => {});
    const { editor } = setup({ fetchPageDescription: vi.fn(async () => stored(0, 5)), updatePageDescription });
    await flush();

    expect(seed).toHaveBeenCalledTimes(1);
    expect(editor.setProviderDocument).toHaveBeenCalledWith(new Uint8Array([1]), 5);
    expect(editor.state.generation).toBe(5);
    expect(updatePageDescription).toHaveBeenCalledWith(expect.objectContaining({ description_generation: 5 }));
  });
});
