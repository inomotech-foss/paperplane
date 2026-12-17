/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

/** A block without questions is an acknowledgement; with questions it is a quiz. */
export type TQuizBlockKind = "acknowledgement" | "quiz";

export type TQuizBlockOption = {
  /** The option's `data-id`; null until UniqueID gives it one. */
  id: string | null;
  text: string;
};

export type TQuizBlockQuestion = {
  /** The question's `data-id`; null until UniqueID gives it one. */
  id: string | null;
  text: string;
  options: TQuizBlockOption[];
};

/** A block as its node holds it: content only, never the answer key. */
export type TQuizBlockContent = {
  /** The block's `data-id`, which the answer key and every attempt refer to. */
  blockId: string | null;
  kind: TQuizBlockKind;
  /** Right answers needed to pass; undefined means every question. */
  passMark: number | undefined;
  questions: TQuizBlockQuestion[];
};

export type TQuizBlockHandlerProps = TQuizBlockContent & {
  /** The block is being authored in an editable editor. */
  editable: boolean;
  /** Changes the `pass-mark` attribute; null clears it. Only while editable. */
  setPassMark: (passMark: number | null) => void;
  /** Appends an empty question with two options. Only while editable. */
  addQuestion: () => void;
};

/**
 * Taking a quiz, its results and its answer key live in the web app's
 * services, which this package must not import from, so the host app injects
 * the panel shown under the block's content. Without a handler the block shows
 * its content only, as version history does.
 */
export type TQuizBlockHandler = {
  renderComponent: (props: TQuizBlockHandlerProps) => React.ReactNode;
};
