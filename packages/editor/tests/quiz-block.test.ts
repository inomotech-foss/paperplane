/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { getSchema } from "@tiptap/core";
import { describe, expect, it } from "vitest";

import { BLOCK_NODE_TYPES, CORE_EXTENSIONS } from "@/constants/extension";
import {
  CoreEditorExtensionsWithoutProps,
  DocumentEditorExtensionsWithoutProps,
} from "@/extensions/core-without-props";
import {
  getAllDocumentFormatsFromDocumentEditorBinaryData,
  getBinaryDataFromDocumentEditorHTMLString,
} from "@/helpers/yjs-utils";

// The editor's own output: paragraphs carry its class.
const P = '<p class="editor-paragraph-block">';

const QUIZ =
  '<quiz-block-component data-id="b1" pass-mark="1">' +
  `${P}Answer the question.</p>` +
  `<quiz-question-component data-id="q1">${P}Where may passwords be shared?</p>` +
  `<quiz-option-component data-id="o1">${P}By e-mail</p></quiz-option-component>` +
  `<quiz-option-component data-id="o2">${P}Only through 1Password</p></quiz-option-component>` +
  "</quiz-question-component>" +
  "</quiz-block-component>";

const roundTrip = (html: string) =>
  getAllDocumentFormatsFromDocumentEditorBinaryData(getBinaryDataFromDocumentEditorHTMLString(html), false).contentHTML;

const schema = getSchema([...CoreEditorExtensionsWithoutProps, ...DocumentEditorExtensionsWithoutProps]);
const paragraph = (text: string) => schema.nodes.paragraph.create(null, schema.text(text));
const option = (id: string) => schema.nodes[CORE_EXTENSIONS.QUIZ_OPTION].create({ id }, paragraph(id));

describe("quiz block", () => {
  it("keeps its nodes, ids and pass mark through the live server's HTML and Y.js conversion", () => {
    // A quiz written through the API reaches the editor this way; the answer key refers to these ids.
    expect(roundTrip(QUIZ)).toBe(QUIZ);
  });

  it("reads a block without questions as an acknowledgement", () => {
    const html = `<quiz-block-component data-id="b2">${P}I have read and understood this policy.</p></quiz-block-component>`;
    expect(roundTrip(html)).toBe(html);
  });

  it("drops attributes that are not content, such as a pasted answer key", () => {
    const html = roundTrip(QUIZ.replace('data-id="o2"', 'data-id="o2" data-correct="true"'));
    expect(html).not.toContain("data-correct");
    expect(html).toContain('data-id="o2"');
  });

  it("refuses a question with fewer than two options", () => {
    const question = schema.nodes[CORE_EXTENSIONS.QUIZ_QUESTION];
    expect(() => question.createChecked({ id: "q" }, [paragraph("Q"), option("a")])).toThrow();
    expect(() => question.createChecked({ id: "q" }, [paragraph("Q"), option("a"), option("b")])).not.toThrow();
  });

  it("gets ids from UniqueID in the browser", () => {
    expect(BLOCK_NODE_TYPES).toEqual(
      expect.arrayContaining([CORE_EXTENSIONS.QUIZ_BLOCK, CORE_EXTENSIONS.QUIZ_QUESTION, CORE_EXTENSIONS.QUIZ_OPTION])
    );
  });
});
