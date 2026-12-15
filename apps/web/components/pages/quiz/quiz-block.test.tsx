// SPDX-License-Identifier: AGPL-3.0-only
// See the LICENSE file for details.

import { fireEvent, render, screen } from "@testing-library/react";
import { SWRConfig } from "swr";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { TPageQuizState } from "@/services/page";
import type { TPageQuizBlockProps } from "./quiz-block";

const quiz = vi.hoisted(() => ({ getState: vi.fn(), submitAttempt: vi.fn(), getStatus: vi.fn() }));
const approval = vi.hoisted(() => ({
  isEnabled: false,
  status: { enabled: false },
  loadFailed: false,
  setViewMode: vi.fn(),
}));

// Keys come back with their values, so the tests can check both.
vi.mock("@plane/i18n", () => ({
  useTranslation: () => ({
    t: (key: string, params?: Record<string, unknown>) => (params ? `${key} ${JSON.stringify(params)}` : key),
  }),
}));
vi.mock("next/navigation", () => ({ useParams: () => ({ workspaceSlug: "ws" }) }));
vi.mock("@plane/blocks/toast", () => ({ setToast: vi.fn() }));
vi.mock("@/services/page", async (importOriginal) => ({
  ...(await importOriginal<object>()),
  PageQuizService: class {
    getState = quiz.getState;
    submitAttempt = quiz.submitAttempt;
    getStatus = quiz.getStatus;
  },
}));
vi.mock("@/components/pages/approval/use-page-approval", () => ({ usePageApproval: () => approval }));
vi.mock("./results", () => ({ PageQuizResults: () => <div data-testid="results" /> }));
vi.mock("./key-panel", () => ({ PageQuizKeyPanel: () => null }));
vi.mock("./take-dialog", () => ({
  PageQuizTakeDialog: (props: { isOpen: boolean; versionId: string | null }) =>
    props.isOpen ? <div data-testid="take-dialog" data-version={props.versionId ?? ""} /> : null,
}));

const { PageQuizBlock } = await import("./quiz-block");
const { PageApprovalStore } = await import("@/store/pages/page-approval.store");

// the block reads the approval through usePageApproval, mocked above
const page = { id: "pg", project_ids: ["p1"], approval: new PageApprovalStore("ws", "p1", "pg") };

const questions: TPageQuizBlockProps["questions"] = [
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
];

const state = (overrides: Partial<TPageQuizState> = {}): TPageQuizState => ({
  block_id: "b1",
  kind: "quiz",
  question_count: 2,
  pass_mark: 2,
  in_version: true,
  version_id: "v1",
  in_force_kind: "",
  revision: null,
  can_take: true,
  take_blocked_reason: null,
  can_manage: false,
  key_complete: null,
  my_status: null,
  my_last_attempt: null,
  ...overrides,
});

const renderBlock = (props: Partial<TPageQuizBlockProps> = {}) =>
  render(
    <SWRConfig value={{ provider: () => new Map(), dedupingInterval: 0 }}>
      <PageQuizBlock
        blockId="b1"
        kind="quiz"
        passMark={2}
        questions={questions}
        editable={false}
        setPassMark={vi.fn()}
        addQuestion={vi.fn()}
        page={page}
        {...props}
      />
    </SWRConfig>
  );

describe("PageQuizBlock", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    Object.assign(approval, { isEnabled: false, status: { enabled: false }, loadFailed: false });
    quiz.getStatus.mockResolvedValue([]);
  });

  it("offers the quiz on a page without approvals", async () => {
    quiz.getState.mockResolvedValue(state());
    renderBlock();

    fireEvent.click(await screen.findByRole("button", { name: "page_quiz_block.take" }));

    expect(quiz.getState).toHaveBeenCalledWith("ws", "p1", "pg", "b1");
    expect(screen.getByTestId("take-dialog").dataset.version).toBe("v1");
    expect(screen.queryByTestId("results")).toBeNull();
  });

  it("is a preview on the draft when approvals are on", async () => {
    Object.assign(approval, { isEnabled: true, status: { enabled: true } });
    quiz.getState.mockResolvedValue(state());
    renderBlock();

    expect(await screen.findByText("page_quiz_block.preview")).toBeTruthy();
    const take = screen.getByRole("button", { name: "page_quiz_block.take" });
    expect(take.hasAttribute("disabled") || take.getAttribute("aria-disabled") === "true").toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "page_quiz_block.view_in_force" }));
    expect(approval.setViewMode).toHaveBeenCalledWith("approved");
  });

  it("records a confirmation against the version in force", async () => {
    Object.assign(approval, { isEnabled: true, status: { enabled: true } });
    quiz.getState.mockResolvedValue(state({ kind: "acknowledgement", question_count: 0, pass_mark: null }));
    quiz.submitAttempt.mockResolvedValue({ passed: true });
    renderBlock({ kind: "acknowledgement", questions: [], versionId: "v-in-force" });

    fireEvent.click(await screen.findByRole("button", { name: "page_quiz_block.confirm" }));

    await vi.waitFor(() =>
      expect(quiz.submitAttempt).toHaveBeenCalledWith("ws", "p1", "pg", "b1", {
        versionId: "v-in-force",
        answers: {},
      })
    );
  });

  it("asks for a new confirmation when the reader confirmed an older revision", async () => {
    quiz.getState.mockResolvedValue(
      state({
        kind: "acknowledgement",
        revision: 3,
        my_status: {
          user_id: "u1",
          user_display: "Ada",
          is_active: true,
          status: "outdated",
          confirmed_version: "v0",
          confirmed_revision: 2,
          confirmed_at: "2027-01-12T09:00:00Z",
          first_passed_at: "2027-01-12T09:00:00Z",
          best_score: null,
          total: null,
          attempts: 1,
          last_attempt_at: "2027-01-12T09:00:00Z",
        },
      })
    );
    renderBlock({ kind: "acknowledgement", questions: [], versionId: "v3" });

    expect(
      await screen.findByText('page_quiz_block.reader.outdated_confirm_revision {"old":2,"current":3}')
    ).toBeTruthy();
    expect(screen.getByRole("button", { name: "page_quiz_block.confirm" })).toBeTruthy();
  });

  it("names the wrong questions of a failed attempt, never the right options", async () => {
    quiz.getState.mockResolvedValue(
      state({
        my_last_attempt: {
          id: "a1",
          page: "pg",
          block_id: "b1",
          kind: "quiz",
          user: "u1",
          user_display: "Ada",
          version: "v1",
          in_force_kind: "",
          revision: null,
          key_revision: 1,
          answers: { q1: "a", q2: "c" },
          wrong: ["q2"],
          score: 1,
          total: 2,
          pass_mark: 2,
          passed: false,
          created_at: "2027-01-12T09:00:00Z",
        },
      })
    );
    renderBlock();

    expect(await screen.findByText('page_quiz_block.reader.not_passed {"score":1,"total":2}')).toBeTruthy();
    expect(screen.getByText('page_quiz_block.reader.wrong_questions {"count":1,"numbers":"2"}')).toBeTruthy();
    expect(screen.getByRole("button", { name: "page_quiz_block.take_again" })).toBeTruthy();
  });

  it("says why the reader cannot take it", async () => {
    quiz.getState.mockResolvedValue(state({ can_take: false, take_blocked_reason: "KEY_INCOMPLETE" }));
    renderBlock();

    expect(await screen.findByText("page_quiz_block.blocked.key_incomplete")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "page_quiz_block.take" })).toBeNull();
  });

  it("shows managers the key, its gaps and everyone's results", async () => {
    quiz.getState.mockResolvedValue(state({ can_manage: true, key_complete: false }));
    renderBlock();

    expect(await screen.findByRole("button", { name: "page_quiz_block.manage.key" })).toBeTruthy();
    expect(screen.getByText("page_quiz_block.manage.key_incomplete")).toBeTruthy();
    expect(screen.getByTestId("results")).toBeTruthy();
  });

  it("waits for the page to be saved when the block is not stored yet", async () => {
    const { ApiError } = await import("@plane/services");
    quiz.getState.mockRejectedValue(
      new ApiError(new Response(null, { status: 404 }), { error_code: "NOT_A_QUIZ_BLOCK", error: "No such block" })
    );
    renderBlock();

    expect(await screen.findByText("page_quiz_block.not_saved")).toBeTruthy();
  });

  it("lets the author set the pass mark and add a question", async () => {
    quiz.getState.mockResolvedValue(state());
    const setPassMark = vi.fn();
    const addQuestion = vi.fn();
    renderBlock({ editable: true, setPassMark, addQuestion });

    fireEvent.change(screen.getByLabelText("page_quiz_block.pass_mark"), { target: { value: "1" } });
    expect(setPassMark).toHaveBeenCalledWith(1);
    fireEvent.change(screen.getByLabelText("page_quiz_block.pass_mark"), { target: { value: "5" } });
    expect(setPassMark).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: "page_quiz_block.add_question" }));
    expect(addQuestion).toHaveBeenCalled();
  });
});
