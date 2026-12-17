/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";
import type { TPageQuizState, TPageQuizStatusRow } from "@/services/page";
import {
  numberQuestions,
  blockedMessageKey,
  effectivePassMark,
  mergeKeyAnswers,
  parsePassMark,
  questionNumbers,
  quizPanelContext,
  readerMessage,
  statusCounts,
  unansweredCount,
  uncoveredQuestions,
} from "./page-quiz";

const questions = [
  {
    id: "q1",
    text: "One",
    options: [
      { id: "a", text: "A" },
      { id: "b", text: "B" },
    ],
  },
  {
    id: "q2",
    text: "Two",
    options: [
      { id: "c", text: "C" },
      { id: "d", text: "D" },
    ],
  },
  {
    id: null,
    text: "New",
    options: [
      { id: null, text: "" },
      { id: null, text: "" },
    ],
  },
];

const row = (overrides: Partial<TPageQuizStatusRow> = {}): TPageQuizStatusRow => ({
  user_id: "u1",
  user_display: "Ada",
  is_active: true,
  status: "missing",
  confirmed_version: null,
  confirmed_revision: null,
  confirmed_at: null,
  first_passed_at: null,
  best_score: null,
  total: null,
  attempts: 0,
  last_attempt_at: null,
  ...overrides,
});

type TMessageState = Pick<TPageQuizState, "kind" | "my_status" | "my_last_attempt" | "revision">;
const state = (overrides: Partial<TMessageState> = {}): TMessageState => ({
  kind: "quiz",
  my_status: null,
  my_last_attempt: null,
  revision: 3,
  ...overrides,
});
const day = (date: string) => date.slice(0, 10);

describe("quizPanelContext", () => {
  it("records on the version in force, previews the draft with approvals and is live without", () => {
    expect(quizPanelContext(true, "v1")).toBe("version");
    expect(quizPanelContext(true, undefined)).toBe("preview");
    expect(quizPanelContext(false, undefined)).toBe("live");
  });
});

describe("readerMessage", () => {
  it("says when the reader passed, on which revision and with what score", () => {
    const mine = row({
      status: "current",
      confirmed_at: "2027-01-12T09:00:00Z",
      first_passed_at: "2027-01-11T09:00:00Z",
      confirmed_revision: 3,
      best_score: 9,
      total: 10,
    });
    expect(readerMessage(state({ my_status: mine }), day)).toEqual({
      key: "page_quiz_block.reader.passed_revision",
      params: { date: "2027-01-11", revision: 3, score: 9, total: 10 },
    });
  });

  it("asks for a new confirmation on an outdated revision", () => {
    const mine = row({ status: "outdated", confirmed_revision: 2, confirmed_at: "2027-01-12T09:00:00Z" });
    expect(readerMessage(state({ kind: "acknowledgement", my_status: mine }), day)).toEqual({
      key: "page_quiz_block.reader.outdated_confirm_revision",
      params: { old: 2, current: 3 },
    });
  });

  it("speaks of an earlier version without approvals", () => {
    const mine = row({ status: "outdated", confirmed_at: "2027-01-12T09:00:00Z" });
    expect(readerMessage(state({ my_status: mine, revision: null }), day)?.key).toBe(
      "page_quiz_block.reader.outdated_quiz"
    );
  });

  it("reports a failed last attempt and nothing before the first one", () => {
    const last = { passed: false, score: 6, total: 10 };
    expect(readerMessage(state({ my_last_attempt: { ...attemptFields, ...last } }), day)).toEqual({
      key: "page_quiz_block.reader.not_passed",
      params: { score: 6, total: 10 },
    });
    expect(readerMessage(state(), day)).toBeUndefined();
  });
});

const attemptFields = {
  id: "a",
  page: "p",
  block_id: "b",
  kind: "quiz" as const,
  user: "u1",
  user_display: "Ada",
  version: "v",
  in_force_kind: "approved",
  revision: 3,
  key_revision: 1,
  answers: {},
  wrong: [],
  score: 0,
  total: 0,
  pass_mark: 8,
  passed: false,
  created_at: "2027-01-12T09:00:00Z",
};

describe("questions and answers", () => {
  it("numbers the wrong questions in block order", () => {
    expect(questionNumbers(questions, ["q2"])).toEqual([2]);
  });

  it("counts questions without an answer, including ones without an id", () => {
    expect(unansweredCount(questions, { q1: "a" })).toBe(2);
  });

  it("keeps answers for questions that are not on screen when saving the key", () => {
    expect(mergeKeyAnswers({ q1: "a", gone: "x" }, { q1: "b", q2: "c" })).toEqual({ q1: "b", gone: "x", q2: "c" });
  });

  it("lists questions the key does not cover, or covers with an option that is gone", () => {
    expect(uncoveredQuestions(questions, { q1: "a", q2: "zzz" })).toEqual([2, 3]);
  });
});

describe("pass mark", () => {
  it("applies the pass mark as the server does", () => {
    expect(effectivePassMark(undefined, 10)).toBe(10);
    expect(effectivePassMark(12, 10)).toBe(10);
    expect(effectivePassMark(8, 10)).toBe(8);
  });

  it("accepts whole numbers up to the question count, and empty to clear", () => {
    expect(parsePassMark("8", 10)).toBe(8);
    expect(parsePassMark("", 10)).toBeNull();
    expect(parsePassMark("11", 10)).toBeUndefined();
    expect(parsePassMark("2.5", 10)).toBeUndefined();
  });
});

describe("status", () => {
  it("counts current, outdated and missing people", () => {
    expect(statusCounts([row({ status: "current" }), row(), row()])).toEqual({ current: 1, outdated: 0, missing: 2 });
  });

  it("has a message for every refusal, and a fallback", () => {
    expect(blockedMessageKey("KEY_INCOMPLETE")).toBe("page_quiz_block.blocked.key_incomplete");
    expect(blockedMessageKey("SOMETHING_NEW")).toBe("page_quiz_block.blocked.unknown");
  });
});

describe("numberQuestions", () => {
  it("numbers questions by position and keys them by id, or by position while they have none", () => {
    expect(numberQuestions([{ id: "q1" }, { id: null }])).toEqual([
      { question: { id: "q1" }, number: 1, key: "q1" },
      { question: { id: null }, number: 2, key: "unsaved-2" },
    ]);
  });
});
