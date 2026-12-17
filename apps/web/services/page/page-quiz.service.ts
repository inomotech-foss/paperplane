/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { ApiSchema } from "@plane/api-types";
import { unwrap } from "@plane/services";
import { isRecord } from "@plane/types";
import { apiClient } from "@/services/api-client";

type TRawAttempt = ApiSchema<"PageQuizAttempt">;
type TRawKey = ApiSchema<"PageQuizKey">;
type TRawKeyState = ApiSchema<"PageQuizKeyState">;
type TRawState = ApiSchema<"PageQuizState">;

/** Question id to option id. */
export type TPageQuizAnswers = Record<string, string>;

/** A confirmation or a marked attempt. It names the questions answered wrong, never the right options. */
export type TPageQuizAttempt = Omit<TRawAttempt, "answers" | "wrong"> & { answers: TPageQuizAnswers; wrong: string[] };
/** Where the current user stands with a block, and what they may do. */
export type TPageQuizState = Omit<TRawState, "my_last_attempt"> & { my_last_attempt: TPageQuizAttempt | null };
/** One expected person's status for a block. */
export type TPageQuizStatusRow = ApiSchema<"PageQuizStatusRow">;
export type TPageQuizStatus = TPageQuizStatusRow["status"];
/** A revision of a block's settings: the answer key and the people expected to confirm or pass. */
export type TPageQuizKey = Omit<TRawKey, "answers" | "expected_users"> & {
  answers: TPageQuizAnswers;
  expected_users: string[];
};
export type TPageQuizKeyState = Omit<TRawKeyState, "key" | "history"> & {
  key: TPageQuizKey | null;
  history: TPageQuizKey[];
};
export type TPageQuizKeyUpdate = ApiSchema<"PageQuizKeyUpdateRequest">;

// The JSON fields come typed as unknown; keep only the shapes the API documents.
const stringList = (value: unknown): string[] =>
  Array.isArray(value) ? value.filter((entry): entry is string => typeof entry === "string") : [];

const stringMap = (value: unknown): TPageQuizAnswers =>
  isRecord(value)
    ? Object.fromEntries(
        Object.entries(value).filter((entry): entry is [string, string] => typeof entry[1] === "string")
      )
    : {};

export const toQuizAttempt = (attempt: TRawAttempt): TPageQuizAttempt => ({
  ...attempt,
  answers: stringMap(attempt.answers),
  wrong: stringList(attempt.wrong),
});

const toQuizKey = (key: TRawKey): TPageQuizKey => ({
  ...key,
  answers: stringMap(key.answers),
  expected_users: stringList(key.expected_users),
});

const toQuizKeyState = (state: TRawKeyState): TPageQuizKeyState => ({
  ...state,
  key: state.key ? toQuizKey(state.key) : null,
  history: state.history.map(toQuizKey),
});

const blockPath = (slug: string, project_id: string, page_id: string, block_id: string) => ({
  path: { slug, project_id, page_id, block_id },
});

/**
 * Acknowledgement and quiz blocks: taking them, their results and their settings.
 * Errors are thrown as `ApiError` from `@plane/services`; refusals carry an `error_code`.
 */
export class PageQuizService {
  async getState(workspaceSlug: string, projectId: string, pageId: string, blockId: string): Promise<TPageQuizState> {
    const state = await unwrap(
      apiClient.GET("/api/workspaces/{slug}/projects/{project_id}/pages/{page_id}/quizzes/{block_id}/", {
        params: blockPath(workspaceSlug, projectId, pageId, blockId),
      })
    );
    return { ...state, my_last_attempt: state.my_last_attempt ? toQuizAttempt(state.my_last_attempt) : null };
  }

  /** Confirms, or answers the quiz; the server marks it. `versionId` is the version the person read. */
  async submitAttempt(
    workspaceSlug: string,
    projectId: string,
    pageId: string,
    blockId: string,
    data: { versionId: string | null; answers: TPageQuizAnswers }
  ): Promise<TPageQuizAttempt> {
    const attempt = await unwrap(
      apiClient.POST("/api/workspaces/{slug}/projects/{project_id}/pages/{page_id}/quizzes/{block_id}/attempts/", {
        params: blockPath(workspaceSlug, projectId, pageId, blockId),
        body: { version_id: data.versionId, answers: data.answers },
      })
    );
    return toQuizAttempt(attempt);
  }

  /** Every expected person's status. Quiz managers only. */
  async getStatus(
    workspaceSlug: string,
    projectId: string,
    pageId: string,
    blockId: string
  ): Promise<TPageQuizStatusRow[]> {
    return unwrap(
      apiClient.GET("/api/workspaces/{slug}/projects/{project_id}/pages/{page_id}/quizzes/{block_id}/status/", {
        params: blockPath(workspaceSlug, projectId, pageId, blockId),
      })
    );
  }

  /** The answer key and expected people. Quiz managers only. */
  async getKey(workspaceSlug: string, projectId: string, pageId: string, blockId: string): Promise<TPageQuizKeyState> {
    const state = await unwrap(
      apiClient.GET("/api/workspaces/{slug}/projects/{project_id}/pages/{page_id}/quizzes/{block_id}/key/", {
        params: blockPath(workspaceSlug, projectId, pageId, blockId),
      })
    );
    return toQuizKeyState(state);
  }

  /** Saves a new settings revision. Fields left out keep their value. */
  async setKey(
    workspaceSlug: string,
    projectId: string,
    pageId: string,
    blockId: string,
    data: TPageQuizKeyUpdate
  ): Promise<TPageQuizKeyState> {
    const state = await unwrap(
      apiClient.PUT("/api/workspaces/{slug}/projects/{project_id}/pages/{page_id}/quizzes/{block_id}/key/", {
        params: blockPath(workspaceSlug, projectId, pageId, blockId),
        body: data,
      })
    );
    return toQuizKeyState(state);
  }
}
