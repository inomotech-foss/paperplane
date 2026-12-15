/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { Node as ProseMirrorNode, Schema } from "@tiptap/pm/model";
import { TextSelection } from "@tiptap/pm/state";
import type { Transaction } from "@tiptap/pm/state";
// constants
import { CORE_EXTENSIONS } from "@/constants/extension";
// types
import type { TQuizBlockContent, TQuizBlockKind, TQuizBlockQuestion } from "@/types";
// local imports
import { QUIZ_MAX_OPTIONS, QUIZ_MIN_OPTIONS } from "./extension-config";

/** The statement a new acknowledgement starts with; the author changes it like any text. */
export const DEFAULT_ACKNOWLEDGEMENT_STATEMENT = "I have read and understood this page.";

const nodeId = (node: ProseMirrorNode): string | null => {
  const id: unknown = node.attrs.id;
  return typeof id === "string" && id ? id : null;
};

const optionCount = (question: ProseMirrorNode) => question.childCount - 1;

/** Reads a block's questions and options from its node, as the server reads them from the HTML. */
export function readQuizBlock(node: ProseMirrorNode): TQuizBlockContent {
  const questions: TQuizBlockQuestion[] = [];
  node.forEach((child) => {
    if (child.type.name !== CORE_EXTENSIONS.QUIZ_QUESTION) return;
    const options: TQuizBlockQuestion["options"] = [];
    let text = "";
    child.forEach((part) => {
      if (part.type.name === CORE_EXTENSIONS.QUIZ_OPTION) options.push({ id: nodeId(part), text: part.textContent });
      else text = part.textContent;
    });
    questions.push({ id: nodeId(child), text, options });
  });
  const passMark: unknown = node.attrs["pass-mark"];
  return {
    blockId: nodeId(node),
    kind: questions.length > 0 ? "quiz" : "acknowledgement",
    passMark: typeof passMark === "number" ? passMark : undefined,
    questions,
  };
}

const paragraph = (schema: Schema, text?: string) =>
  schema.nodes[CORE_EXTENSIONS.PARAGRAPH].create(null, text ? schema.text(text) : undefined);

const createOption = (schema: Schema) =>
  schema.nodes[CORE_EXTENSIONS.QUIZ_OPTION].createChecked(null, paragraph(schema));

export const createQuizQuestion = (schema: Schema) =>
  schema.nodes[CORE_EXTENSIONS.QUIZ_QUESTION].createChecked(null, [
    paragraph(schema),
    ...Array.from({ length: QUIZ_MIN_OPTIONS }, () => createOption(schema)),
  ]);

/** A new block: an acknowledgement with its statement, or a quiz with one empty question. */
export function createQuizBlock(schema: Schema, kind: TQuizBlockKind) {
  const type = schema.nodes[CORE_EXTENSIONS.QUIZ_BLOCK];
  if (kind === "acknowledgement") return type.createChecked(null, paragraph(schema, DEFAULT_ACKNOWLEDGEMENT_STATEMENT));
  return type.createChecked(null, [paragraph(schema), createQuizQuestion(schema)]);
}

/** Puts the cursor at the start of the first textblock at or after `pos`. */
const selectStart = (tr: Transaction, pos: number) => {
  tr.setSelection(TextSelection.near(tr.doc.resolve(pos)));
};

/** Appends an empty question to the block at `blockPos` and moves the cursor into it. */
export function appendQuizQuestion(tr: Transaction, blockPos: number): boolean {
  const block = tr.doc.nodeAt(blockPos);
  if (block?.type.name !== CORE_EXTENSIONS.QUIZ_BLOCK) return false;
  const insertAt = blockPos + block.nodeSize - 1;
  tr.insert(insertAt, createQuizQuestion(tr.doc.type.schema));
  selectStart(tr, insertAt + 1);
  return true;
}

/** Inserts an empty option after the option at `optionPos`, or at the end of the question at `questionPos`. */
export function insertQuizOption(tr: Transaction, pos: number): boolean {
  const node = tr.doc.nodeAt(pos);
  const $pos = tr.doc.resolve(pos);
  let question: ProseMirrorNode | null | undefined;
  let insertAt: number;
  if (node?.type.name === CORE_EXTENSIONS.QUIZ_OPTION) {
    question = $pos.parent;
    insertAt = pos + node.nodeSize;
  } else if (node?.type.name === CORE_EXTENSIONS.QUIZ_QUESTION) {
    question = node;
    insertAt = pos + node.nodeSize - 1;
  } else return false;
  if (question.type.name !== CORE_EXTENSIONS.QUIZ_QUESTION || optionCount(question) >= QUIZ_MAX_OPTIONS) return false;
  tr.insert(insertAt, createOption(tr.doc.type.schema));
  selectStart(tr, insertAt + 1);
  return true;
}

/**
 * Removes the question or option at `pos`. An option goes only while its
 * question keeps the minimum; the cursor lands at the end of what preceded it.
 */
export function removeQuizNode(tr: Transaction, pos: number): boolean {
  const node = tr.doc.nodeAt(pos);
  if (!node) return false;
  if (node.type.name === CORE_EXTENSIONS.QUIZ_OPTION) {
    if (optionCount(tr.doc.resolve(pos).parent) <= QUIZ_MIN_OPTIONS) return false;
  } else if (node.type.name !== CORE_EXTENSIONS.QUIZ_QUESTION) return false;
  tr.delete(pos, pos + node.nodeSize);
  tr.setSelection(TextSelection.near(tr.doc.resolve(Math.max(pos - 1, 0)), -1));
  return true;
}

/** The position of the nearest ancestor of the selection with the given type, or undefined. */
export function ancestorPos(tr: Transaction, type: CORE_EXTENSIONS): number | undefined {
  const { $from } = tr.selection;
  for (let depth = $from.depth; depth > 0; depth--) {
    if ($from.node(depth).type.name === type) return $from.before(depth);
  }
  return undefined;
}
