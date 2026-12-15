/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { mergeAttributes, Node } from "@tiptap/core";
// constants
import { CORE_EXTENSIONS } from "@/constants/extension";

export const QUIZ_MIN_OPTIONS = 2;
export const QUIZ_MAX_OPTIONS = 8;

/**
 * The block's id, its questions' and its options' ids are what the answer key
 * and every recorded attempt refer to, so they must survive the HTML and Y.js
 * round-trips the live server does without the UniqueID extension. Each node
 * therefore declares the attribute itself, in the shape UniqueID gives it.
 */
const idAttribute = {
  id: {
    default: null,
    parseHTML: (element: HTMLElement) => element.getAttribute("data-id"),
    renderHTML: (attributes: Record<string, unknown>) => {
      const value = attributes.id;
      return typeof value === "string" && value ? { "data-id": value } : {};
    },
  },
};

function passMark(value: string | null) {
  const parsed = Number(value);
  if (!value || !Number.isInteger(parsed) || parsed < 0) return null;
  return parsed;
}

/**
 * An acknowledgement or a quiz. Without questions it is an acknowledgement:
 * the paragraphs are the statement a reader confirms. With questions it is a
 * quiz, marked on the server against an answer key that is deliberately not a
 * node attribute: it never enters the document, its versions or the PDF.
 * There is no mode attribute that could disagree with the content.
 */
export const QuizBlockExtensionConfig = Node.create({
  name: CORE_EXTENSIONS.QUIZ_BLOCK,
  group: "block",
  content: `${CORE_EXTENSIONS.PARAGRAPH}+ ${CORE_EXTENSIONS.QUIZ_QUESTION}*`,
  isolating: true,
  defining: true,

  addAttributes() {
    return {
      ...idAttribute,
      "pass-mark": {
        default: null,
        parseHTML: (element) => passMark(element.getAttribute("pass-mark")),
      },
    };
  },

  parseHTML() {
    return [{ tag: "quiz-block-component" }];
  },

  renderHTML({ HTMLAttributes }) {
    return ["quiz-block-component", mergeAttributes(HTMLAttributes), 0];
  },
});

/** One question: its text, then the options to choose from. Exactly one option is right. */
export const QuizQuestionExtensionConfig = Node.create({
  name: CORE_EXTENSIONS.QUIZ_QUESTION,
  content: `${CORE_EXTENSIONS.PARAGRAPH} ${CORE_EXTENSIONS.QUIZ_OPTION}{${QUIZ_MIN_OPTIONS},${QUIZ_MAX_OPTIONS}}`,
  isolating: true,
  defining: true,

  addAttributes() {
    return { ...idAttribute };
  },

  parseHTML() {
    return [{ tag: "quiz-question-component" }];
  },

  renderHTML({ HTMLAttributes }) {
    return ["quiz-question-component", mergeAttributes(HTMLAttributes), 0];
  },
});

/** One option of a question. Whether it is the right one is not stored here. */
export const QuizOptionExtensionConfig = Node.create({
  name: CORE_EXTENSIONS.QUIZ_OPTION,
  content: CORE_EXTENSIONS.PARAGRAPH,
  isolating: true,
  defining: true,

  addAttributes() {
    return { ...idAttribute };
  },

  parseHTML() {
    return [{ tag: "quiz-option-component" }];
  },

  renderHTML({ HTMLAttributes }) {
    return ["quiz-option-component", mergeAttributes(HTMLAttributes), 0];
  },
});
