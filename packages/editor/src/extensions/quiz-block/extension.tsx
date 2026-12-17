/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { Editor } from "@tiptap/core";
import { TextSelection } from "@tiptap/pm/state";
import type { Transaction } from "@tiptap/pm/state";
import { NodeViewContent, NodeViewWrapper, ReactNodeViewRenderer } from "@tiptap/react";
import type { NodeViewProps } from "@tiptap/react";
import { Plus, Trash2, X } from "lucide-react";
// constants
import { CORE_EXTENSIONS } from "@/constants/extension";
// types
import type { TQuizBlockHandler, TQuizBlockKind } from "@/types";
// local imports
import {
  QUIZ_MAX_OPTIONS,
  QuizBlockExtensionConfig,
  QuizOptionExtensionConfig,
  QuizQuestionExtensionConfig,
} from "./extension-config";
import {
  ancestorPos,
  appendQuizQuestion,
  createQuizBlock,
  insertQuizOption,
  readQuizBlock,
  removeQuizNode,
} from "./helpers";

declare module "@tiptap/core" {
  interface Commands<ReturnType> {
    [CORE_EXTENSIONS.QUIZ_BLOCK]: {
      insertQuizBlock: (kind: TQuizBlockKind) => ReturnType;
    };
  }
}

type TQuizBlockOptions = {
  renderComponent: TQuizBlockHandler["renderComponent"] | undefined;
};

/** Runs a quiz edit at the node view's position, as one undoable step. */
function runAt(editor: Editor, getPos: NodeViewProps["getPos"], edit: (tr: Transaction, pos: number) => boolean) {
  const pos = getPos();
  if (typeof pos !== "number") return;
  editor
    .chain()
    .focus()
    .command(({ tr }) => edit(tr, pos))
    .run();
}

const actionClassName =
  "flex items-center gap-1 rounded-sm px-1.5 py-0.5 text-11 text-tertiary transition-colors hover:bg-layer-1 hover:text-secondary";

function QuizBlockView(props: NodeViewProps & TQuizBlockOptions) {
  const { editor, getPos, node, renderComponent, updateAttributes } = props;
  const content = readQuizBlock(node);

  return (
    <NodeViewWrapper className="editor-quiz-block-component" data-kind={content.kind}>
      <NodeViewContent className="editor-quiz-block-content" />
      {renderComponent && (
        <div contentEditable={false} className="editor-quiz-block-panel">
          {renderComponent({
            ...content,
            editable: editor.isEditable,
            setPassMark: (passMark) => updateAttributes({ "pass-mark": passMark }),
            addQuestion: () => runAt(editor, getPos, appendQuizQuestion),
          })}
        </div>
      )}
    </NodeViewWrapper>
  );
}

function QuizQuestionView(props: NodeViewProps) {
  const { editor, getPos, node } = props;
  const options = node.childCount - 1;

  return (
    <NodeViewWrapper className="editor-quiz-question-component" data-options={options}>
      <NodeViewContent className="editor-quiz-question-content" />
      {editor.isEditable && (
        <div contentEditable={false} className="editor-quiz-question-actions flex items-center gap-1">
          {options < QUIZ_MAX_OPTIONS && (
            <button type="button" className={actionClassName} onClick={() => runAt(editor, getPos, insertQuizOption)}>
              <Plus className="size-3" />
              Add option
            </button>
          )}
          <button
            type="button"
            className={actionClassName}
            aria-label="Remove question"
            onClick={() => runAt(editor, getPos, removeQuizNode)}
          >
            <Trash2 className="size-3" />
          </button>
        </div>
      )}
    </NodeViewWrapper>
  );
}

function QuizOptionView(props: NodeViewProps) {
  const { editor, getPos } = props;

  return (
    <NodeViewWrapper className="editor-quiz-option-component">
      <span contentEditable={false} className="editor-quiz-option-marker" aria-hidden />
      <NodeViewContent className="editor-quiz-option-content" />
      {editor.isEditable && (
        <button
          type="button"
          contentEditable={false}
          className={`editor-quiz-option-remove ${actionClassName}`}
          aria-label="Remove option"
          onClick={() => runAt(editor, getPos, removeQuizNode)}
        >
          <X className="size-3" />
        </button>
      )}
    </NodeViewWrapper>
  );
}

/**
 * The block with its panel. The node stays registered without a handler, so
 * version history and other read-only mounts show the questions without one.
 */
export function QuizBlockExtension(handler: TQuizBlockHandler | undefined) {
  return QuizBlockExtensionConfig.extend<TQuizBlockOptions>({
    addOptions(this) {
      return {
        ...this.parent?.(),
        renderComponent: handler?.renderComponent,
      };
    },

    addCommands() {
      return {
        insertQuizBlock:
          (kind) =>
          ({ tr, dispatch, state }) => {
            const node = createQuizBlock(state.schema, kind);
            if (dispatch) {
              tr.replaceSelectionWith(node);
              // The selection lands at the end of the block's last paragraph: the statement of an
              // acknowledgement, which is right, or the last option of a quiz, which moves to the intro.
              const blockPos = ancestorPos(tr, CORE_EXTENSIONS.QUIZ_BLOCK);
              if (kind === "quiz" && blockPos !== undefined) {
                tr.setSelection(TextSelection.create(tr.doc, blockPos + 2));
              }
              tr.scrollIntoView();
            }
            return true;
          },
      };
    },

    addNodeView() {
      const { renderComponent } = this.options;
      return ReactNodeViewRenderer((props: NodeViewProps) => (
        <QuizBlockView {...props} renderComponent={renderComponent} />
      ));
    },
  });
}

export const QuizQuestionExtension = QuizQuestionExtensionConfig.extend({
  addKeyboardShortcuts() {
    return {
      // From the question's text, Enter goes on to its first option.
      Enter: ({ editor }) => {
        const { $from, empty } = editor.state.selection;
        if (!empty || $from.depth < 2 || $from.node(-1).type.name !== CORE_EXTENSIONS.QUIZ_QUESTION) return false;
        const questionPos = $from.before(-1);
        return editor.commands.setTextSelection(questionPos + 1 + $from.node(-1).child(0).nodeSize + 2);
      },
    };
  },

  addNodeView() {
    return ReactNodeViewRenderer(QuizQuestionView);
  },
});

/** The position of the option holding an empty selection, or undefined. */
function optionPos(editor: Editor) {
  const { $from, empty } = editor.state.selection;
  if (!empty || $from.depth < 2 || $from.node(-1).type.name !== CORE_EXTENSIONS.QUIZ_OPTION) return undefined;
  return $from.before(-1);
}

export const QuizOptionExtension = QuizOptionExtensionConfig.extend({
  addKeyboardShortcuts() {
    return {
      // Enter adds the next option; a question never splits into loose paragraphs.
      Enter: ({ editor }) => {
        const pos = optionPos(editor);
        if (pos === undefined) return false;
        editor.commands.command(({ tr }) => insertQuizOption(tr, pos));
        return true;
      },
      // Backspace in an empty option removes it while the question keeps enough options.
      Backspace: ({ editor }) => {
        const pos = optionPos(editor);
        if (pos === undefined || editor.state.selection.$from.parent.content.size > 0) return false;
        return editor.commands.command(({ tr }) => removeQuizNode(tr, pos));
      },
    };
  },

  addNodeView() {
    return ReactNodeViewRenderer(QuizOptionView);
  },
});
