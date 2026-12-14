/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { Extension, connectedPayload, onConfigurePayload } from "@hocuspocus/server";
import type RedisClient from "ioredis";
import { logger } from "@plane/logger";
import { CONTENT_CHANNEL, applyContentEvent } from "@/lib/content-events";
import { sendDocumentGeneration } from "@/lib/document-generation";
import { AppError } from "@/lib/errors";
import { waitForRedisReady } from "@/lib/wait-for-redis";
import { redisManager } from "@/redis";

const sharedClient = (): RedisClient | null => redisManager.getClient();

/**
 * Keeps open pages apart from bodies replaced outside the editor: drops a page the API replaced, and tells each
 * editor which generation of the page it is synced with. Uses its own subscriber, since the Redis extension reads
 * every message on its connection as a document update.
 */
export class ContentEvents implements Extension {
  name = "ContentEvents";
  private subscriber: RedisClient | null = null;

  constructor(private readonly getClient: () => RedisClient | null = sharedClient) {}

  async onConfigure({ instance }: onConfigurePayload) {
    const client = this.getClient();
    if (!client) {
      logger.warn(
        "[CONTENT_EVENTS] Redis is not available, a page replaced through the API is reloaded only on its next save or connection"
      );
      return;
    }
    const subscriber = client.duplicate();
    this.subscriber = subscriber;
    subscriber.on("message", (channel: string, message: string) => {
      if (channel !== CONTENT_CHANNEL) return;
      applyContentEvent(instance, message).catch((error: unknown) => {
        logger.error("[CONTENT_EVENTS] Dropping a replaced page failed", new AppError(error));
      });
    });
    await waitForRedisReady(subscriber);
    await subscriber.subscribe(CONTENT_CHANNEL);
    logger.info(`[CONTENT_EVENTS] Subscribed to ${CONTENT_CHANNEL}`);
  }

  async connected({ connection }: connectedPayload) {
    sendDocumentGeneration(connection);
  }

  async onDestroy() {
    this.subscriber?.disconnect();
    this.subscriber = null;
  }
}
