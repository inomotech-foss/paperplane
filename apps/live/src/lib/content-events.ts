/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { Hocuspocus } from "@hocuspocus/server";
import type RedisClient from "ioredis";
import { z } from "zod";
import { getDocumentGeneration } from "@plane/editor/lib";
import { logger } from "@plane/logger";
import { AppError } from "@/lib/errors";
import { findDocument, isStaleGeneration, replaceDocument } from "@/lib/document-generation";

/** The API publishes here when it replaces a page body. Must match LIVE_CONTENT_CHANNEL in the API. */
export const CONTENT_CHANNEL = "paperplane:live-content";

const eventSchema = z.object({ page: z.string().min(1), generation: z.number().int().nonnegative() });

type TContentEvent = z.infer<typeof eventSchema>;

const parseEvent = (message: string): TContentEvent | null => {
  try {
    const event = eventSchema.safeParse(JSON.parse(message));
    return event.success ? event.data : null;
  } catch {
    return null;
  }
};

/**
 * Drops the open copy of a page whose body was replaced outside the editor.
 *
 * The copy holds the old body, and Yjs cannot merge a body written as HTML into it: diffing it in leaves every
 * browser's local copy of the old body to come back on its next sync. So every server that holds the page drops its
 * copy unsaved, tells the editors to discard theirs, and the page loads again at the new generation.
 */
export const applyContentEvent = async (instance: Hocuspocus, message: string): Promise<boolean> => {
  const event = parseEvent(message);
  if (!event) {
    logger.warn(`Ignoring a malformed content event: ${message.slice(0, 200)}`);
    return false;
  }
  const document = await findDocument(instance, event.page);
  if (!document || !isStaleGeneration(getDocumentGeneration(document), event.generation)) return false;
  await replaceDocument(instance, document, event.generation);
  return true;
};

/** Tells every live server that a page was replaced, when this one finds out first (its save was refused). */
export const publishContentEvent = async (client: RedisClient | null, page: string, generation: number) => {
  if (!client) return;
  try {
    await client.publish(CONTENT_CHANNEL, JSON.stringify({ page, generation } satisfies TContentEvent));
  } catch (error) {
    logger.error("Could not tell the other live servers that a page was replaced", new AppError(error));
  }
};
