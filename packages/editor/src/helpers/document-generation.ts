/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type * as Y from "yjs";

/*
 * A page body written outside the editor (the API, a data upgrade, an import) starts a new generation of the page's
 * Yjs document: the API raises `description_generation` and drops the binary, and the live server rebuilds the
 * document from the HTML. Yjs merges by history, so state of an older generation must never be merged into a newer
 * one: the replaced body would come back next to the new one. The live server and the browsers therefore keep
 * track of the generation the state they hold belongs to, and discard it when it is not the current one.
 */

/** Stateless message from the live server: the generation of the document the connection is synced with. */
export const DOCUMENT_GENERATION_MESSAGE = "document_generation";
/** Stateless message from the live server: the body was replaced, discard the local document and reconnect. */
export const DOCUMENT_REPLACED_MESSAGE = "document_replaced";
/** Why the live server refuses a connection whose local state is of another generation. */
export const DOCUMENT_REPLACED_REASON = "document-replaced";
/** Declared for local state whose generation is not known. The live server never accepts it. */
export const UNKNOWN_DOCUMENT_GENERATION = -1;
/** The API response header with the generation of the binary in the body. */
export const DOCUMENT_GENERATION_HEADER = "X-Description-Generation";

const generations = new WeakMap<Y.Doc, number>();

/** The generation the document's state belongs to, or null while it is not known. */
export const getDocumentGeneration = (doc: Y.Doc): number | null => generations.get(doc) ?? null;

export const setDocumentGeneration = (doc: Y.Doc, generation: number): void => {
  generations.set(doc, generation);
};

/**
 * The generation a client declares when it connects: null for a document without any state, which can join any
 * generation, and UNKNOWN_DOCUMENT_GENERATION for state of an unknown one.
 */
export const declaredDocumentGeneration = (doc: Y.Doc): number | null => {
  const generation = getDocumentGeneration(doc);
  if (generation !== null) return generation;
  return doc.store.clients.size > 0 ? UNKNOWN_DOCUMENT_GENERATION : null;
};

/** A generation as the API sends it in a header or body. Null for a missing or malformed value. */
export const parseDocumentGeneration = (value: unknown): number | null => {
  const generation = typeof value === "string" && value.trim() !== "" ? Number(value) : value;
  return typeof generation === "number" && Number.isInteger(generation) && generation >= 0 ? generation : null;
};

export type TDocumentGenerationMessage = {
  type: typeof DOCUMENT_GENERATION_MESSAGE | typeof DOCUMENT_REPLACED_MESSAGE;
  generation: number;
};

export const createDocumentGenerationMessage = (type: TDocumentGenerationMessage["type"], generation: number): string =>
  JSON.stringify({ type, generation } satisfies TDocumentGenerationMessage);

/** Reads a generation message from a stateless payload. Null for any other payload. */
export const readDocumentGenerationMessage = (payload: string): TDocumentGenerationMessage | null => {
  let message: unknown;
  try {
    message = JSON.parse(payload);
  } catch {
    return null;
  }
  if (typeof message !== "object" || message === null || !("type" in message) || !("generation" in message)) {
    return null;
  }
  const { type } = message;
  if (type !== DOCUMENT_GENERATION_MESSAGE && type !== DOCUMENT_REPLACED_MESSAGE) return null;
  const generation = parseDocumentGeneration(message.generation);
  return generation === null ? null : { type, generation };
};
