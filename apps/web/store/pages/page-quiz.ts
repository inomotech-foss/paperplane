/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { TQuizBlockQuestion } from "@plane/editor";
import { ApiError } from "@plane/services";
import { readString } from "@plane/types";
import type { TPageQuizAnswers, TPageQuizState, TPageQuizStatus, TPageQuizStatusRow } from "@/services/page";

/**
 * Where a block's panel is shown:
 * - `version`: the version in force, where readers confirm or take the quiz when approvals are on;
 * - `preview`: the draft of a page with approvals on, where attempts are not recorded;
 * - `live`: a page without approvals, where attempts go to the version holding the current body.
 */
export type TQuizPanelContext = "version" | "preview" | "live";

export const quizPanelContext = (approvalsEnabled: boolean, versionId: string | undefined): TQuizPanelContext => {
  if (versionId) return "version";
  return approvalsEnabled ? "preview" : "live";
};

export const quizStateKey = (pageId: string, blockId: string) => `PAGE_QUIZ_${pageId}_${blockId}`;
export const quizStatusKey = (pageId: string, blockId: string) => `PAGE_QUIZ_STATUS_${pageId}_${blockId}`;
export const quizKeyKey = (pageId: string, blockId: string) => `PAGE_QUIZ_KEY_${pageId}_${blockId}`;

/** The refusal code of a quiz request that failed, e.g. NOT_A_QUIZ_BLOCK. */
export const quizErrorCode = (error: unknown): string | undefined =>
  error instanceof ApiError ? readString(error.data, "error_code") : undefined;

const BLOCKED_KEYS: Record<string, string> = {
  VERSION_NOT_IN_FORCE: "page_quiz_block.blocked.version_not_in_force",
  NOT_A_QUIZ_BLOCK: "page_quiz_block.blocked.not_in_version",
  KEY_INCOMPLETE: "page_quiz_block.blocked.key_incomplete",
  PAGE_FROZEN: "page_quiz_block.blocked.page_frozen",
  PAGE_ARCHIVED: "page_quiz_block.blocked.page_archived",
  HUMAN_SESSION_REQUIRED: "page_quiz_block.blocked.human_session_required",
  NOT_A_PARTICIPANT: "page_quiz_block.blocked.not_a_participant",
};

/** The translation key for why the user cannot take or confirm the block. */
export const blockedMessageKey = (reason: string | null | undefined) =>
  (reason && BLOCKED_KEYS[reason]) || "page_quiz_block.blocked.unknown";

export const STATUS_KEYS: Record<TPageQuizStatus, string> = {
  current: "page_quiz_block.status.current",
  outdated: "page_quiz_block.status.outdated",
  missing: "page_quiz_block.status.missing",
};

export const statusVariant = (status: TPageQuizStatus): "success" | "warning" | "danger" => {
  if (status === "current") return "success";
  return status === "outdated" ? "warning" : "danger";
};

/** A sentence about the reader's own standing, as a translation key and its values; undefined when there is none. */
export type TQuizReaderMessage = { key: string; params: Record<string, string | number> };

export const readerMessage = (
  state: Pick<TPageQuizState, "kind" | "my_status" | "my_last_attempt" | "revision">,
  formatDate: (date: string) => string
): TQuizReaderMessage | undefined => {
  const { kind, my_status: mine, my_last_attempt: last, revision } = state;
  const isQuiz = kind === "quiz";
  if (mine?.status === "current" && mine.confirmed_at) {
    const params = {
      date: formatDate(isQuiz ? (mine.first_passed_at ?? mine.confirmed_at) : mine.confirmed_at),
      revision: mine.confirmed_revision ?? "",
      score: mine.best_score ?? 0,
      total: mine.total ?? 0,
    };
    const base = isQuiz ? "page_quiz_block.reader.passed" : "page_quiz_block.reader.confirmed";
    return { key: mine.confirmed_revision === null ? base : `${base}_revision`, params };
  }
  if (mine?.status === "outdated") {
    const base = isQuiz ? "page_quiz_block.reader.outdated_quiz" : "page_quiz_block.reader.outdated_confirm";
    if (mine.confirmed_revision !== null && revision !== null)
      return { key: `${base}_revision`, params: { old: mine.confirmed_revision, current: revision } };
    return { key: base, params: {} };
  }
  if (last && !last.passed) {
    return { key: "page_quiz_block.reader.not_passed", params: { score: last.score ?? 0, total: last.total ?? 0 } };
  }
  return undefined;
};

/** The reader is done for now: confirmed or passed on what is in force. */
export const isCurrent = (state: Pick<TPageQuizState, "my_status">) => state.my_status?.status === "current";

/** 1-based numbers of the questions with these ids, in the order of the block. */
export const questionNumbers = (questions: Pick<TQuizBlockQuestion, "id">[], ids: string[]): number[] => {
  const wanted = new Set(ids);
  return questions.flatMap((question, index) => (question.id && wanted.has(question.id) ? [index + 1] : []));
};

export type TNumberedQuestion<T> = { question: T; number: number; key: string };

/**
 * Questions with their number on screen and a React key: the question's id, or its position while
 * it has none yet (just added, not stored), since there is nothing else to tell it apart.
 */
export const numberQuestions = <T extends Pick<TQuizBlockQuestion, "id">>(questions: T[]): TNumberedQuestion<T>[] =>
  questions.map((question, position) => ({
    question,
    number: position + 1,
    key: question.id ?? `unsaved-${position + 1}`,
  }));

/** Questions the reader has not answered yet. */
export const unansweredCount = (questions: Pick<TQuizBlockQuestion, "id">[], answers: TPageQuizAnswers) =>
  questions.filter((question) => !question.id || !answers[question.id]).length;

/**
 * The answers to save: the existing key, with the questions on screen set as chosen. Questions
 * that are not on screen (say, only in the version in force) keep their answer, so saving from the
 * draft never empties the key of the version readers take.
 */
export const mergeKeyAnswers = (existing: TPageQuizAnswers, chosen: TPageQuizAnswers): TPageQuizAnswers => ({
  ...existing,
  ...chosen,
});

/** 1-based numbers of the questions on screen that have no answer in the key. */
export const uncoveredQuestions = (questions: TQuizBlockQuestion[], answers: TPageQuizAnswers): number[] =>
  questions.flatMap((question, index) => {
    const answer = question.id ? answers[question.id] : undefined;
    return answer && question.options.some((option) => option.id === answer) ? [] : [index + 1];
  });

export type TQuizStatusCounts = Record<TPageQuizStatus, number>;

export const statusCounts = (rows: Pick<TPageQuizStatusRow, "status">[]): TQuizStatusCounts => {
  const counts: TQuizStatusCounts = { current: 0, outdated: 0, missing: 0 };
  for (const row of rows) counts[row.status] += 1;
  return counts;
};

/** The pass mark as the server applies it: missing or above the total means every question. */
export const effectivePassMark = (passMark: number | undefined, total: number) =>
  passMark === undefined || passMark > total ? total : passMark;

/** A pass mark typed by the author: a whole number from 0 to the question count, or null to clear it. */
export const parsePassMark = (value: string, total: number): number | null | undefined => {
  if (value.trim() === "") return null;
  const parsed = Number(value);
  if (!Number.isInteger(parsed) || parsed < 0 || parsed > total) return undefined;
  return parsed;
};
