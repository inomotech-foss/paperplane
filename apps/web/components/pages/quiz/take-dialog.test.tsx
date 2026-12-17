// SPDX-License-Identifier: AGPL-3.0-only
// See the LICENSE file for details.

import { fireEvent, render, screen } from "@testing-library/react";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

const quiz = vi.hoisted(() => ({ submitAttempt: vi.fn() }));

vi.mock("@plane/i18n", () => ({
  useTranslation: () => ({
    t: (key: string, params?: Record<string, unknown>) => (params ? `${key} ${JSON.stringify(params)}` : key),
  }),
}));
vi.mock("@plane/blocks/toast", () => ({ setToast: vi.fn() }));
vi.mock("@/services/page", () => ({
  PageQuizService: class {
    submitAttempt = quiz.submitAttempt;
  },
}));

const { PageQuizTakeDialog } = await import("./take-dialog");

const questions = [
  {
    id: "q1",
    text: "Where may passwords be shared?",
    options: [
      { id: "a", text: "By e-mail" },
      { id: "b", text: "1Password" },
    ],
  },
  {
    id: "q2",
    text: "Who owns a policy?",
    options: [
      { id: "c", text: "Nobody" },
      { id: "d", text: "Its owner" },
    ],
  },
];

const renderDialog = (onSubmitted = vi.fn()) =>
  render(
    <PageQuizTakeDialog
      isOpen
      onClose={vi.fn()}
      onSubmitted={onSubmitted}
      workspaceSlug="ws"
      projectId="p1"
      pageId="pg"
      blockId="b1"
      versionId="v1"
      questions={questions}
    />
  );

// jsdom has no PointerEvent, which the radio group dispatches
class TestPointerEvent extends MouseEvent {
  readonly pointerId: number;
  constructor(type: string, init: PointerEventInit = {}) {
    super(type, init);
    this.pointerId = init.pointerId ?? 1;
  }
}

beforeAll(() => {
  if (!("PointerEvent" in window)) Object.defineProperty(window, "PointerEvent", { value: TestPointerEvent });
});

describe("PageQuizTakeDialog", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("submits one answer per question and marks the wrong ones without revealing the right option", async () => {
    quiz.submitAttempt.mockResolvedValue({ passed: false, score: 1, total: 2, pass_mark: 2, wrong: ["q2"] });
    const onSubmitted = vi.fn();
    renderDialog(onSubmitted);

    const submit = await screen.findByRole("button", { name: "page_quiz_block.submit" });
    expect(screen.getByText('page_quiz_block.unanswered {"count":2}')).toBeTruthy();

    fireEvent.click(screen.getByRole("radio", { name: "1Password" }));
    fireEvent.click(screen.getByRole("radio", { name: "Nobody" }));
    fireEvent.click(submit);

    await vi.waitFor(() =>
      expect(quiz.submitAttempt).toHaveBeenCalledWith("ws", "p1", "pg", "b1", {
        versionId: "v1",
        answers: { q1: "b", q2: "c" },
      })
    );
    expect(await screen.findByText('page_quiz_block.result.failed {"score":1,"total":2,"passMark":2}')).toBeTruthy();
    expect(screen.getAllByText("page_quiz_block.result.wrong")).toHaveLength(1);
    expect(onSubmitted).toHaveBeenCalled();

    // trying again starts from empty answers
    fireEvent.click(screen.getByRole("button", { name: "page_quiz_block.try_again" }));
    expect(screen.getByText('page_quiz_block.unanswered {"count":2}')).toBeTruthy();
  });
});
