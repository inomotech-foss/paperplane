/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { NodeViewWrapper, NodeViewContent, useEditorState } from "@tiptap/react";
import type { NodeViewProps } from "@tiptap/react";
import ts from "highlight.js/lib/languages/typescript";
import { common, createLowlight } from "lowlight";
import { CopyOutline, TickOutline } from "@makeplane/propel/icons";
import { useState } from "react";
// ui
import { Tooltip } from "@makeplane/propel/components/tooltip";
// plane utils
import { cn } from "@plane/utils";
// helpers
import { readString } from "@plane/types";
// types
import { MERMAID_LANGUAGE } from "./mermaid/render";
import { useMermaid } from "./mermaid/use-mermaid";
import { ECodeBlockAttributeNames } from "./types";

// we just have ts support for now
const lowlight = createLowlight(common);
lowlight.register("ts", ts);

/** Whether the user is typing in this block. */
const isCursorInside = ({ editor, getPos, node }: Pick<NodeViewProps, "editor" | "getPos" | "node">) => {
  if (!editor.isEditable || !editor.isFocused) return false;
  const pos = getPos();
  if (pos === undefined) return false;
  const { from, to } = editor.state.selection;
  return from > pos && to < pos + node.nodeSize;
};

/** Keeps the cursor where it is, so a click on a button does not end the edit. */
const keepFocus = (event: React.MouseEvent) => event.preventDefault();

const actionClassName =
  "rounded-md border border-subtle bg-layer-1 px-2 py-1 text-12 text-secondary transition-colors hover:text-primary";

export function CodeBlockComponent({ editor, getPos, node }: NodeViewProps) {
  const [copied, setCopied] = useState(false);
  const isMermaid = readString(node.attrs, ECodeBlockAttributeNames.LANGUAGE) === MERMAID_LANGUAGE;
  const { svg, error } = useMermaid(isMermaid ? node.textContent : undefined);
  const isEditing = useEditorState({
    editor,
    selector: () => isMermaid && isCursorInside({ editor, getPos, node }),
  });
  // The source is hidden only behind a diagram that is up to date with it.
  const isSourceVisible = !svg || error !== undefined || isEditing;
  // derived values
  const blockId = readString(node.attrs, ECodeBlockAttributeNames.ID);

  const copyToClipboard = async (e: React.MouseEvent<HTMLButtonElement, MouseEvent>) => {
    try {
      await navigator.clipboard.writeText(node.textContent);
      setCopied(true);
      setTimeout(() => setCopied(false), 1000);
    } catch {
      setCopied(false);
    }
    e.preventDefault();
    e.stopPropagation();
  };

  const editSource = () => {
    const pos = getPos();
    if (pos !== undefined) editor.commands.focus(pos + node.nodeSize - 1);
  };

  return (
    <NodeViewWrapper key={blockId} className="code-block group/code relative">
      <Tooltip label="Copy code">
        <button
          type="button"
          className={cn(
            "group/button absolute top-2 right-2 z-10 hidden size-8 items-center justify-center rounded-md border border-subtle bg-layer-1 backdrop-blur-sm transition duration-150 ease-in-out group-hover/code:flex",
            {
              "bg-success-subtle hover:bg-success-subtle-1 active:bg-success-subtle-1": copied,
            }
          )}
          onMouseDown={keepFocus}
          onClick={(e) => void copyToClipboard(e)}
        >
          {copied ? (
            <TickOutline className="h-3 w-3 text-success-primary" />
          ) : (
            <CopyOutline className="h-3 w-3 text-tertiary group-hover/button:text-primary" />
          )}
        </button>
      </Tooltip>

      <pre className={cn("my-2 rounded-lg bg-layer-3 p-4 text-primary", { hidden: !isSourceVisible })}>
        <NodeViewContent<"code"> as="code" className="whitespace-pre-wrap" />
      </pre>
      {isMermaid && (
        <div contentEditable={false}>
          {error !== undefined && (
            <p role="alert" className="my-2 text-12 whitespace-pre-wrap text-danger-primary">
              {error}
            </p>
          )}
          {svg && (
            // Mermaid sanitises the markup it returns, and `renderMermaid` filters
            // its links. `contain` keeps styles from the source inside the block.
            <div
              className="my-2 flex justify-center overflow-x-auto [contain:content]"
              dangerouslySetInnerHTML={{ __html: svg }}
            />
          )}
          {editor.isEditable && svg && error === undefined && (
            <div className={cn("absolute top-2 right-12 z-10 hidden group-hover/code:block", { block: isEditing })}>
              <button
                type="button"
                className={actionClassName}
                onMouseDown={keepFocus}
                onClick={isEditing ? () => editor.commands.blur() : editSource}
              >
                {isEditing ? "Done" : "Edit diagram"}
              </button>
            </div>
          )}
        </div>
      )}
    </NodeViewWrapper>
  );
}
