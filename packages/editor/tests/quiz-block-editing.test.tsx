/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { Editor } from "@tiptap/core";
import type { Node as ProseMirrorNode } from "@tiptap/pm/model";
import { TextSelection } from "@tiptap/pm/state";
import { afterEach, describe, expect, it } from "vitest";

import { CORE_EXTENSIONS } from "@/constants/extension";
import { CustomStarterKitExtension } from "@/extensions/starter-kit";
import {
  DEFAULT_ACKNOWLEDGEMENT_STATEMENT,
  QuizBlockExtension,
  QuizOptionExtension,
  QuizQuestionExtension,
  appendQuizQuestion,
  insertQuizOption,
  readQuizBlock,
  removeQuizNode,
} from "@/extensions/quiz-block";
import { documentSlashCommandOptions } from "@/extensions/slash-commands/document-options";

const P = '<p class="editor-paragraph-block">';
const option = (id: string, text: string) =>
  `<quiz-option-component data-id="${id}">${P}${text}</p></quiz-option-component>`;
const QUIZ =
  '<quiz-block-component data-id="b1" pass-mark="1">' +
  `${P}Answer the questions.</p>` +
  `<quiz-question-component data-id="q1">${P}Where may passwords be shared?</p>` +
  option("o1", "By e-mail") +
  option("o2", "Only through 1Password") +
  "</quiz-question-component>" +
  "</quiz-block-component>";

let editor: Editor | undefined;

const makeEditor = (content: string) => {
  editor = new Editor({
    element: document.createElement("div"),
    extensions: [
      CustomStarterKitExtension({ enableHistory: true }),
      QuizBlockExtension(undefined),
      QuizQuestionExtension,
      QuizOptionExtension,
    ],
    content,
  });
  return editor;
};

afterEach(() => {
  editor?.destroy();
  editor = undefined;
});

/** The first node of the type, with its position. */
const find = (doc: ProseMirrorNode, type: CORE_EXTENSIONS, nth = 0) => {
  const found: { node: ProseMirrorNode; pos: number }[] = [];
  doc.descendants((node, pos) => {
    if (node.type.name === type) found.push({ node, pos });
  });
  return found[nth];
};

const block = (e: Editor) => readQuizBlock(find(e.state.doc, CORE_EXTENSIONS.QUIZ_BLOCK).node);

/** Puts the cursor at the end of the text of the nth node of the type. */
const cursorIn = (e: Editor, type: CORE_EXTENSIONS, nth = 0) => {
  const { node, pos } = find(e.state.doc, type, nth);
  e.view.dispatch(e.state.tr.setSelection(TextSelection.near(e.state.doc.resolve(pos + node.nodeSize - 1), -1)));
};

describe("reading a quiz block", () => {
  it("reads ids, texts and the pass mark, and never a key", () => {
    const e = makeEditor(QUIZ);
    expect(block(e)).toEqual({
      blockId: "b1",
      kind: "quiz",
      passMark: 1,
      questions: [
        {
          id: "q1",
          text: "Where may passwords be shared?",
          options: [
            { id: "o1", text: "By e-mail" },
            { id: "o2", text: "Only through 1Password" },
          ],
        },
      ],
    });
  });

  it("reads a block without questions as an acknowledgement", () => {
    const e = makeEditor(`<quiz-block-component data-id="b2">${P}I confirm.</p></quiz-block-component>`);
    expect(block(e)).toEqual({ blockId: "b2", kind: "acknowledgement", passMark: undefined, questions: [] });
  });
});

describe("inserting a block", () => {
  it("inserts an acknowledgement with its statement", () => {
    const e = makeEditor("<p></p>");
    e.commands.insertQuizBlock("acknowledgement");
    expect(block(e)).toMatchObject({ kind: "acknowledgement", questions: [] });
    expect(find(e.state.doc, CORE_EXTENSIONS.QUIZ_BLOCK).node.textContent).toBe(DEFAULT_ACKNOWLEDGEMENT_STATEMENT);
  });

  it("inserts a quiz with one question of two options and puts the cursor in its intro", () => {
    const e = makeEditor("<p></p>");
    e.commands.insertQuizBlock("quiz");
    const content = block(e);
    expect(content.kind).toBe("quiz");
    expect(content.questions).toHaveLength(1);
    expect(content.questions[0].options).toHaveLength(2);
    const { $from } = e.state.selection;
    expect($from.node(-1).type.name).toBe(CORE_EXTENSIONS.QUIZ_BLOCK);
  });

  it("offers /acknowledgement and /quiz in the document editor's slash menu", () => {
    const keys = documentSlashCommandOptions.map((item) => item.key);
    expect(keys).toEqual(expect.arrayContaining(["acknowledgement", "quiz"]));
  });
});

describe("editing questions and options", () => {
  it("appends a question", () => {
    const e = makeEditor(QUIZ);
    const { pos } = find(e.state.doc, CORE_EXTENSIONS.QUIZ_BLOCK);
    e.commands.command(({ tr }) => appendQuizQuestion(tr, pos));
    expect(block(e).questions).toHaveLength(2);
  });

  it("adds options up to eight and no more", () => {
    const e = makeEditor(QUIZ);
    for (let i = 0; i < 10; i++) {
      const { pos } = find(e.state.doc, CORE_EXTENSIONS.QUIZ_QUESTION);
      e.commands.command(({ tr }) => insertQuizOption(tr, pos));
    }
    expect(block(e).questions[0].options).toHaveLength(8);
  });

  it("removes an option only while the question keeps two", () => {
    const e = makeEditor(QUIZ);
    const first = find(e.state.doc, CORE_EXTENSIONS.QUIZ_OPTION);
    expect(e.commands.command(({ tr }) => removeQuizNode(tr, first.pos))).toBe(false);

    const question = find(e.state.doc, CORE_EXTENSIONS.QUIZ_QUESTION);
    e.commands.command(({ tr }) => insertQuizOption(tr, question.pos));
    const again = find(e.state.doc, CORE_EXTENSIONS.QUIZ_OPTION);
    expect(e.commands.command(({ tr }) => removeQuizNode(tr, again.pos))).toBe(true);
    expect(block(e).questions[0].options.map((o) => o.text)).toEqual(["Only through 1Password", ""]);
  });

  it("turns the block into an acknowledgement when its last question goes", () => {
    const e = makeEditor(QUIZ);
    const { pos } = find(e.state.doc, CORE_EXTENSIONS.QUIZ_QUESTION);
    e.commands.command(({ tr }) => removeQuizNode(tr, pos));
    expect(block(e)).toMatchObject({ kind: "acknowledgement", questions: [] });
  });

  it("adds the next option on Enter in an option", () => {
    const e = makeEditor(QUIZ);
    cursorIn(e, CORE_EXTENSIONS.QUIZ_OPTION, 1);
    e.view.someProp("handleKeyDown", (handler) => handler(e.view, new KeyboardEvent("keydown", { key: "Enter" })));
    expect(block(e).questions[0].options).toHaveLength(3);
    expect(e.state.selection.$from.node(-1).type.name).toBe(CORE_EXTENSIONS.QUIZ_OPTION);
  });

  it("removes an empty option on Backspace", () => {
    const e = makeEditor(QUIZ);
    const question = find(e.state.doc, CORE_EXTENSIONS.QUIZ_QUESTION);
    e.commands.command(({ tr }) => insertQuizOption(tr, question.pos));
    cursorIn(e, CORE_EXTENSIONS.QUIZ_OPTION, 2);
    e.view.someProp("handleKeyDown", (handler) => handler(e.view, new KeyboardEvent("keydown", { key: "Backspace" })));
    expect(block(e).questions[0].options).toHaveLength(2);
  });
});
