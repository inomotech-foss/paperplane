/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { HocuspocusProvider } from "@hocuspocus/provider";
// react
import { useCallback, useEffect, useEffectEvent, useRef, useState } from "react";
// indexeddb
import { IndexeddbPersistence } from "y-indexeddb";
// yjs
import * as Y from "yjs";
// helpers
import {
  DOCUMENT_GENERATION_MESSAGE,
  DOCUMENT_REPLACED_MESSAGE,
  DOCUMENT_REPLACED_REASON,
  declaredDocumentGeneration,
  getDocumentGeneration,
  parseDocumentGeneration,
  readDocumentGenerationMessage,
  setDocumentGeneration,
} from "@/helpers/document-generation";
import { STORED_PAGE_ORIGIN } from "@/helpers/yjs-utils";
// types
import type { CollaborationState, CollabStage, CollaborationError } from "@/types/collaboration";

// Helper to check if a close code indicates a forced close
const isForcedCloseCode = (code: number | undefined): boolean => {
  if (!code) return false;
  // All custom close codes (4000-4003) are treated as forced closes
  return code >= 4000 && code <= 4003;
};

type UseYjsSetupArgs = {
  docId: string;
  serverUrl: string;
  authToken: string;
  onStateChange?: (state: CollaborationState) => void;
  options?: {
    maxConnectionAttempts?: number;
    authTimeoutMs?: number;
    syncTimeoutMs?: number;
  };
};

const DEFAULT_MAX_RETRIES = 3;
// Both stay above the live server's own bounds, so a slow server answers before the client gives up:
// authentication calls the API with a 20 s timeout, and a load allows 30 s for the page fetch plus 10 s for Redis.
// The provider also drops a socket that receives nothing for 30 s. handleClose reports that as a sync timeout too.
const DEFAULT_AUTH_TIMEOUT_MS = 30_000;
const DEFAULT_SYNC_TIMEOUT_MS = 45_000;

// Sent by the live server when it gives up loading the document
const DOCUMENT_LOAD_TIMEOUT_REASON = "document-load-timeout";

const isSyncTimeout = (stage: CollabStage) => stage.kind === "disconnected" && stage.error.type === "sync-timeout";

// The live server announces a forced close with a stateless message, then sends a
// CLOSE message that the provider reports as code 1000 on a socket that stays open.
const readForceCloseCode = (payload: string): number | null => {
  try {
    const message: unknown = JSON.parse(payload);
    if (typeof message !== "object" || message === null) return null;
    if (!("type" in message) || message.type !== "force_close") return null;
    return "code" in message && typeof message.code === "number" ? message.code : 4000;
  } catch {
    return null;
  }
};

// Where the generation of the local copy is kept, next to the copy itself
const LOCAL_GENERATION_KEY = "document-generation";

/** The token with the generation the local copy belongs to, so the server can refuse a copy of a replaced body. */
const withGeneration = (authToken: string, generation: number | null): string => {
  let token: unknown;
  try {
    token = JSON.parse(authToken);
  } catch {
    return authToken;
  }
  if (typeof token !== "object" || token === null || Array.isArray(token)) return authToken;
  return JSON.stringify({ ...token, generation });
};

type TYjsSession = { provider: HocuspocusProvider; ydoc: Y.Doc; local: IndexeddbPersistence };

export const useYjsSetup = ({ docId, serverUrl, authToken, onStateChange, options }: UseYjsSetupArgs) => {
  const authTimeoutMs = options?.authTimeoutMs ?? DEFAULT_AUTH_TIMEOUT_MS;
  const syncTimeoutMs = options?.syncTimeoutMs ?? DEFAULT_SYNC_TIMEOUT_MS;
  // Current collaboration stage
  const [stage, setStage] = useState<CollabStage>({ kind: "initial" });

  // Cache readiness state
  const [hasCachedContent, setHasCachedContent] = useState(false);
  const [isCacheReady, setIsCacheReady] = useState(false);

  // Provider, Y.Doc and its local copy in state (nullable until effect runs)
  const [yjsSession, setYjsSession] = useState<TYjsSession | null>(null);
  // Raised when the page body was replaced outside the editor, to start over with an empty document
  const [sessionKey, setSessionKey] = useState(0);

  // Use refs for values that need to be mutated from callbacks
  const retryCountRef = useRef(0);
  const forcedCloseSignalRef = useRef(false);
  const forcedCloseCodeRef = useRef<number | null>(null);
  const isDisposedRef = useRef(false);
  const stageRef = useRef<CollabStage>({ kind: "initial" });
  const hasUnsyncedChangesRef = useRef(false);
  const lastReconnectTimeRef = useRef(0);

  const notifyStateChange = useEffectEvent((state: CollaborationState) => onStateChange?.(state));

  // Create/destroy provider in effect (not during render)
  useEffect(() => {
    // Reset refs when creating new provider (e.g., document switch)
    retryCountRef.current = 0;
    isDisposedRef.current = false;
    forcedCloseSignalRef.current = false;
    forcedCloseCodeRef.current = null;
    stageRef.current = { kind: "initial" };
    hasUnsyncedChangesRef.current = false;
    let syncTimer: ReturnType<typeof setTimeout> | undefined;
    let isAuthenticatedWithoutSync = false;
    let isReplaced = false;

    // The local copy in IndexedDB loads into the document before the first connection, so the token can say which
    // generation the document holds. A copy of a replaced body is then refused before any of it reaches the server.
    const ydoc = new Y.Doc();
    const local = new IndexeddbPersistence(docId, ydoc);
    const loadLocalGeneration = async () => {
      await local.whenSynced;
      const stored = parseDocumentGeneration(await local.get(LOCAL_GENERATION_KEY));
      if (stored !== null && getDocumentGeneration(ydoc) === null) setDocumentGeneration(ydoc, stored);
    };
    const localGenerationLoaded = loadLocalGeneration().catch((error: unknown) =>
      console.error("Error reading the local copy's generation:", error)
    );
    const getToken = async () => {
      await localGenerationLoaded;
      return withGeneration(authToken, declaredDocumentGeneration(ydoc));
    };

    const reportState = () => {
      const current = stageRef.current;
      notifyStateChange({
        stage: current,
        isServerSynced: current.kind === "synced",
        isServerDisconnected: current.kind === "disconnected",
        hasUnsyncedChanges: hasUnsyncedChangesRef.current,
      });
    };

    const setStageTo = (newStage: CollabStage) => {
      stageRef.current = newStage;
      setStage(newStage);
      reportState();
    };

    const setUnsyncedChanges = (value: boolean) => {
      if (hasUnsyncedChangesRef.current === value) return;
      hasUnsyncedChangesRef.current = value;
      reportState();
    };

    const stopSyncWatchdog = () => {
      clearTimeout(syncTimer);
      syncTimer = undefined;
    };

    // A socket that never authenticates or never syncs reports a sync timeout, and is dropped so the provider
    // retries. A retry joins a load that is still running on the server, so a slow load is not cut off.
    const reportSyncTimeout = (message: string) => {
      stopSyncWatchdog();
      if (!isSyncTimeout(stageRef.current))
        setStageTo({ kind: "disconnected", error: { type: "sync-timeout", message } });
      provider.configuration.websocketProvider.webSocket?.close();
    };

    const startSyncWatchdog = (timeoutMs: number, message: string) => {
      stopSyncWatchdog();
      syncTimer = setTimeout(() => {
        syncTimer = undefined;
        if (isDisposedRef.current || stageRef.current.kind === "synced") return;
        reportSyncTimeout(message);
      }, timeoutMs);
    };

    // During a sync timeout the page stays disconnected until a sync succeeds.
    const awaitSync = () => {
      isAuthenticatedWithoutSync = false;
      startSyncWatchdog(authTimeoutMs, `Not authenticated within ${authTimeoutMs} ms`);
      if (!isSyncTimeout(stageRef.current)) setStageTo({ kind: "awaiting-sync" });
    };

    // The page body was replaced outside the editor. The document and its local copy hold the old body, and Yjs would
    // merge it back into the new one, so both are discarded and the page loads again from the server.
    const discardAndReload = () => {
      if (isReplaced || isDisposedRef.current) return;
      isReplaced = true;
      permanentlyStopProvider();
      setIsCacheReady(false);
      setHasCachedContent(false);
      local
        .clearData()
        .catch((error: unknown) => console.error("Error discarding the local copy of a replaced page:", error))
        .finally(() => setSessionKey((key) => key + 1));
    };

    const provider = new HocuspocusProvider({
      name: docId,
      document: ydoc,
      token: getToken,
      url: serverUrl,
      onAuthenticated: () => {
        if (isDisposedRef.current) return;
        isAuthenticatedWithoutSync = true;
        startSyncWatchdog(syncTimeoutMs, `Not synced within ${syncTimeoutMs} ms`);
      },
      onAuthenticationFailed: ({ reason }) => {
        if (isDisposedRef.current) return;
        if (reason === DOCUMENT_REPLACED_REASON) {
          discardAndReload();
          return;
        }
        if (reason === DOCUMENT_LOAD_TIMEOUT_REASON) {
          reportSyncTimeout("The server could not load the document");
          return;
        }
        stopSyncWatchdog();
        const error: CollaborationError = { type: "auth-failed", message: "Authentication failed" };
        setStageTo({ kind: "disconnected", error });
      },
      onConnect: () => {
        if (isDisposedRef.current) {
          provider?.disconnect();
          return;
        }
        awaitSync();
      },
      onStatus: ({ status: providerStatus }) => {
        if (isDisposedRef.current) return;
        if (providerStatus === "connecting") {
          if (isSyncTimeout(stageRef.current)) return;
          // Derive whether this is initial connect or reconnection from retry count
          const isReconnecting = retryCountRef.current > 0;
          setStageTo(
            isReconnecting ? { kind: "reconnecting", attempt: retryCountRef.current } : { kind: "connecting" }
          );
        } else if (providerStatus === "disconnected") {
          // Do not transition here; let handleClose decide the final stage
        } else if (providerStatus === "connected") {
          awaitSync();
        }
      },
      onStateless: ({ payload }) => {
        const generationMessage = readDocumentGenerationMessage(payload);
        if (generationMessage?.type === DOCUMENT_REPLACED_MESSAGE) {
          discardAndReload();
          return;
        }
        if (generationMessage?.type === DOCUMENT_GENERATION_MESSAGE) {
          setDocumentGeneration(ydoc, generationMessage.generation);
          local
            .set(LOCAL_GENERATION_KEY, generationMessage.generation)
            .catch((error: unknown) => console.error("Error storing the local copy's generation:", error));
          return;
        }
        const code = readForceCloseCode(payload);
        if (code === null) return;
        forcedCloseSignalRef.current = true;
        forcedCloseCodeRef.current = code;
      },
      onSynced: () => {
        if (isDisposedRef.current) return;
        stopSyncWatchdog();
        isAuthenticatedWithoutSync = false;
        retryCountRef.current = 0;
        setStageTo({ kind: "synced" });
      },
    });

    const pauseProvider = () => {
      stopSyncWatchdog();
      const wsProvider = provider.configuration.websocketProvider;
      if (wsProvider) {
        try {
          wsProvider.shouldConnect = false;
          wsProvider.disconnect();
        } catch (error) {
          console.error(`Error pausing websocketProvider:`, error);
        }
      }
    };

    function permanentlyStopProvider() {
      isDisposedRef.current = true;
      stopSyncWatchdog();

      // v3's provider.destroy() also tears down the websocket it created
      try {
        provider.destroy();
      } catch (error) {
        console.error(`Error destroying provider:`, error);
      }
    }

    const handleClose = (closeEvent: { event?: { code?: number; reason?: string } }) => {
      if (isDisposedRef.current) return;
      // Edits sent while synced that the server never confirmed
      if (stageRef.current.kind === "synced" && provider.hasUnsyncedChanges) setUnsyncedChanges(true);

      const closeCode = forcedCloseCodeRef.current ?? closeEvent.event?.code;
      const wsProvider = provider.configuration.websocketProvider;
      const shouldConnect = wsProvider.shouldConnect;
      const isForcedClose = isForcedCloseCode(closeCode) || forcedCloseSignalRef.current || shouldConnect === false;

      if (isForcedClose) {
        // Determine if this is a manual disconnect or a permanent error
        const isManualDisconnect = shouldConnect === false;
        // Pausing after a forced close closes the socket again. Keep the server's error.
        if (isManualDisconnect && stageRef.current.kind === "disconnected") return;

        const error: CollaborationError = {
          type: "forced-close",
          code: closeCode || 0,
          message: isManualDisconnect ? "Manually disconnected" : "Server forced connection close",
        };
        setStageTo({ kind: "disconnected", error });

        retryCountRef.current = 0;
        forcedCloseSignalRef.current = false;
        forcedCloseCodeRef.current = null;

        // Only pause if it's a real forced close (not manual disconnect)
        // Manual disconnect leaves it as is (shouldConnect=false already set if manual)
        if (!isManualDisconnect) {
          pauseProvider();
        }
      } else if (wsProvider.webSocket?.readyState === WebSocket.OPEN) {
        // The server closed the document but not the socket (e.g. while draining).
        // Closing the socket lets the provider reconnect, likely to another server.
        wsProvider.webSocket.close();
      } else if (isAuthenticatedWithoutSync) {
        // The provider drops a socket that receives nothing for 30 s, which a slow load can outlast
        isAuthenticatedWithoutSync = false;
        reportSyncTimeout("Closed before the server synced the page");
      } else if (isSyncTimeout(stageRef.current)) {
        // Keep reconnecting with the provider's backoff until a sync succeeds
        stopSyncWatchdog();
      } else {
        // Transient connection loss: attempt reconnection
        stopSyncWatchdog();
        retryCountRef.current++;

        if (retryCountRef.current >= DEFAULT_MAX_RETRIES) {
          // Exceeded max retry attempts
          const error: CollaborationError = {
            type: "max-retries",
            message: `Failed to connect after ${DEFAULT_MAX_RETRIES} attempts`,
          };
          setStageTo({ kind: "disconnected", error });

          pauseProvider();
        } else {
          // Still have retries left, move to reconnecting
          setStageTo({ kind: "reconnecting", attempt: retryCountRef.current });
        }
      }
    };

    provider.on("close", handleClose);

    // Only tracked while not synced. While synced, edits reach the server within milliseconds, and tracking
    // every keystroke would re-render the page twice per key.
    const handleDocumentUpdate = (_update: Uint8Array, origin: unknown) => {
      if (
        origin === provider ||
        origin === STORED_PAGE_ORIGIN ||
        origin instanceof IndexeddbPersistence ||
        stageRef.current.kind === "synced"
      )
        return;
      setUnsyncedChanges(true);
    };
    const handleUnsyncedChanges = ({ number }: { number: number }) => {
      if (number === 0) setUnsyncedChanges(false);
    };
    provider.document.on("update", handleDocumentUpdate);
    provider.on("unsyncedChanges", handleUnsyncedChanges);

    setYjsSession({ provider, ydoc, local });

    // Handle page visibility changes (sleep/wake, tab switching)
    const handleVisibilityChange = (event?: Event) => {
      if (isDisposedRef.current) return;

      const isVisible = document.visibilityState === "visible";
      const isFocus = event?.type === "focus";

      if (isVisible || isFocus) {
        // Throttle reconnection attempts to avoid double-firing (visibility + focus)
        const now = Date.now();
        if (now - lastReconnectTimeRef.current < 1000) {
          return;
        }

        const wsProvider = provider.configuration.websocketProvider;
        if (!wsProvider) return;

        const ws = wsProvider.webSocket;
        const isStale = ws?.readyState === WebSocket.CLOSED || ws?.readyState === WebSocket.CLOSING;

        // If disconnected or stale, re-enable reconnection and force reconnect
        if (isStale || stageRef.current.kind === "disconnected") {
          lastReconnectTimeRef.current = now;

          // Re-enable connection on tab focus (even if manually disconnected before sleep)
          wsProvider.shouldConnect = true;

          // Reset retry count for fresh reconnection attempt
          retryCountRef.current = 0;

          // A sync timeout keeps its stage until a sync succeeds
          if (!isSyncTimeout(stageRef.current)) setStageTo({ kind: "connecting" });

          wsProvider.disconnect();
          wsProvider.connect();
        }
      }
    };

    // Handle online/offline events
    const handleOnline = () => {
      if (isDisposedRef.current) return;

      const wsProvider = provider.configuration.websocketProvider;
      if (wsProvider) {
        wsProvider.shouldConnect = true;
        wsProvider.disconnect();
        wsProvider.connect();
      }
    };

    document.addEventListener("visibilitychange", handleVisibilityChange);
    window.addEventListener("focus", handleVisibilityChange);
    window.addEventListener("online", handleOnline);

    return () => {
      try {
        provider.off("close", handleClose);
        provider.off("unsyncedChanges", handleUnsyncedChanges);
        provider.document.off("update", handleDocumentUpdate);
      } catch (error) {
        console.error(`Error unregistering close handler:`, error);
      }

      document.removeEventListener("visibilitychange", handleVisibilityChange);
      window.removeEventListener("focus", handleVisibilityChange);
      window.removeEventListener("online", handleOnline);

      permanentlyStopProvider();
      // a discarded copy is destroyed by clearing it
      if (!isReplaced) {
        try {
          void local.destroy();
        } catch (error) {
          console.error(`Error destroying local provider:`, error);
        }
      }
    };
    // sessionKey starts a new session, with an empty document, after the page body was replaced
    // oxlint-disable-next-line react/exhaustive-effect-dependencies
  }, [docId, serverUrl, authToken, authTimeoutMs, syncTimeoutMs, sessionKey]);

  // Cache readiness of the local copy
  useEffect(() => {
    if (!yjsSession) return;
    let isCurrent = true;
    const { local } = yjsSession;
    const markCacheReady = async () => {
      await local.whenSynced;
      if (!isCurrent) return;
      setIsCacheReady(true);
      setHasCachedContent(local.doc.getXmlFragment("default").length > 0);
    };
    void markCacheReady();
    return () => {
      isCurrent = false;
    };
  }, [yjsSession]);

  // Observe Y.Doc content changes to update hasCachedContent (catches fallback scenario)
  useEffect(() => {
    if (!yjsSession || !isCacheReady) return;

    const fragment = yjsSession.ydoc.getXmlFragment("default");
    let lastHasContent = false;

    const updateCachedContentFlag = () => {
      const len = fragment?.length ?? 0;
      const hasContent = len > 0;

      // Only update state if the boolean value actually changed
      if (hasContent !== lastHasContent) {
        lastHasContent = hasContent;
        setHasCachedContent(hasContent);
      }
    };
    // Initial check (handles fallback content loaded before this effect runs)
    updateCachedContentFlag();

    // Use observeDeep to catch nested changes (keystrokes modify Y.XmlText inside Y.XmlElement)
    fragment.observeDeep(updateCachedContentFlag);

    return () => {
      try {
        fragment.unobserveDeep(updateCachedContentFlag);
      } catch (error) {
        console.error("Error unobserving fragment:", error);
      }
    };
  }, [yjsSession, isCacheReady]);

  // Derived values for convenience
  const isServerSynced = stage.kind === "synced";
  const isServerDisconnected = stage.kind === "disconnected";
  const isDocReady = isServerSynced || isServerDisconnected || (isCacheReady && hasCachedContent);

  const signalForcedClose = useCallback((value: boolean) => {
    forcedCloseSignalRef.current = value;
  }, []);

  // Don't return anything until provider is ready - guarantees non-null provider
  if (!yjsSession) {
    return null;
  }

  return {
    provider: yjsSession.provider,
    ydoc: yjsSession.ydoc,
    state: {
      stage,
      hasCachedContent,
      isCacheReady,
      isServerSynced,
      isServerDisconnected,
      isDocReady,
    },
    actions: {
      signalForcedClose,
    },
  };
};
