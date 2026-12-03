/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { Connection, Document, Hocuspocus } from "@hocuspocus/server";
import {
  DOCUMENT_GENERATION_MESSAGE,
  DOCUMENT_REPLACED_MESSAGE,
  DOCUMENT_REPLACED_REASON,
  createDocumentGenerationMessage,
  getDocumentGeneration,
} from "@plane/editor/lib";
import { logger } from "@plane/logger";
import { AppError } from "@/lib/errors";

/*
 * A page body written outside the editor starts a new generation of the page's document (see
 * apps/api/plane/utils/live_content.py). A document loaded before that holds the old body, and Yjs would merge it
 * into the new one. Such a document is replaced: its editors are told to discard their copies, it is closed without
 * being saved, and the next connection loads the page again.
 */

const UNLOAD_TIMEOUT_MS = 5_000;
// lets the replace message reach the editors before their document closes
const MESSAGE_DELIVERY_MS = 50;

const replacedDocuments = new WeakSet<Document>();
const unloads = new WeakMap<Document, Promise<boolean>>();

/** Hocuspocus sends `reason` to the client as the PermissionDenied reason. */
export class DocumentReplacedError extends Error {
  readonly reason = DOCUMENT_REPLACED_REASON;
}

/** A replaced document is never saved again, and answers no other server. */
export const isDocumentReplaced = (document: Document): boolean => replacedDocuments.has(document);

/** Whether a document of `held` generation holds an older body than `current`. An unknown generation is stale. */
export const isStaleGeneration = (held: number | null, current: number): boolean => held === null || held < current;

/** A fixed Yjs client for building a generation from its HTML, so servers doing it at once build the same document. */
export const clientIdForGeneration = (pageId: string, generation: number): number => {
  // FNV-1a over the page and generation, kept in the 31-bit range Yjs itself draws client ids from
  let hash = 0x811c9dc5;
  for (const char of `${pageId.toLowerCase()}:${generation}`) {
    hash ^= char.charCodeAt(0);
    hash = Math.imul(hash, 0x01000193);
  }
  return (hash >>> 0) & 0x7fffffff;
};

/** Tells a connection which generation it is synced with, so its browser can keep its local copy apart. */
export const sendDocumentGeneration = (connection: Connection) => {
  const generation = getDocumentGeneration(connection.document);
  if (generation === null || isDocumentReplaced(connection.document)) return;
  connection.sendStateless(createDocumentGenerationMessage(DOCUMENT_GENERATION_MESSAGE, generation));
};

const waitForUnload = (instance: Hocuspocus, document: Document, timeoutMs: number): Promise<boolean> =>
  new Promise((resolve) => {
    const deadline = Date.now() + timeoutMs;
    const check = () => {
      if (instance.documents.get(document.name) !== document) resolve(true);
      else if (Date.now() > deadline) resolve(false);
      else setTimeout(check, 20);
    };
    check();
  });

const unload = async (instance: Hocuspocus, document: Document, generation: number): Promise<boolean> => {
  const message = createDocumentGenerationMessage(DOCUMENT_REPLACED_MESSAGE, generation);
  const connections = document.getConnections();
  for (const connection of connections) {
    try {
      connection.sendStateless(message);
    } catch (error) {
      logger.error("Could not tell an editor that the page was replaced", new AppError(error));
    }
  }
  await new Promise((resolve) => setTimeout(resolve, MESSAGE_DELIVERY_MS));
  // An editor from before generations does not know the message. Closing the document makes it reconnect.
  for (const connection of document.getConnections()) {
    try {
      connection.close({ code: 1000, reason: DOCUMENT_REPLACED_REASON });
    } catch (error) {
      logger.error("Could not close an editor of a replaced page", new AppError(error));
    }
  }
  // A pending save runs now and skips the document. Hocuspocus unloads it once nothing is pending.
  const debounceId = `onStoreDocument-${document.name}`;
  if (instance.debouncer.isDebounced(debounceId)) void instance.debouncer.executeNow(debounceId);
  void instance.unloadDocument(document);

  const unloaded = await waitForUnload(instance, document, UNLOAD_TIMEOUT_MS);
  if (unloaded)
    logger.info(`Replaced page ${document.name} with generation ${generation} (${connections.length} editors)`);
  else logger.warn(`Page ${document.name} was replaced but is still loaded`);
  return unloaded;
};

/**
 * Drops a document whose body was replaced outside the editor. Resolves with whether it is unloaded, so a new
 * connection is not attached to it.
 */
export const replaceDocument = (instance: Hocuspocus, document: Document, generation: number): Promise<boolean> => {
  const running = unloads.get(document);
  if (running) return running;
  replacedDocuments.add(document);
  const unloading = unload(instance, document, generation);
  unloads.set(document, unloading);
  return unloading;
};

/** The loaded or loading document with this name, ignoring case like the page ids the API sends. */
export const findDocument = async (instance: Hocuspocus, name: string): Promise<Document | undefined> => {
  const wanted = name.toLowerCase();
  const matches = (documentName: string) => documentName.toLowerCase() === wanted;
  const loading = [...instance.loadingDocuments].find(([documentName]) => matches(documentName))?.[1];
  if (loading) return loading.catch(() => undefined);
  return [...instance.documents.values()].find((document) => matches(document.name));
};

/**
 * Before a connection joins, makes sure the server holds no document older than `generation`. Throws when an old
 * one could not be unloaded, so the connection is retried instead of joining it.
 */
export const dropStaleDocument = async (instance: Hocuspocus, name: string, generation: number): Promise<void> => {
  const document = await findDocument(instance, name);
  if (!document) return;
  if (!isDocumentReplaced(document) && !isStaleGeneration(getDocumentGeneration(document), generation)) return;
  if (!(await replaceDocument(instance, document, generation))) {
    throw new AppError(`Page ${name} was replaced and is still unloading`);
  }
};
