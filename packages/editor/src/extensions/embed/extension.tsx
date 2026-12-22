/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { NodeViewWrapper, ReactNodeViewRenderer } from "@tiptap/react";
import type { NodeViewProps } from "@tiptap/react";
// constants
import { CORE_EXTENSIONS } from "@/constants/extension";
// helpers
import { readString } from "@plane/types";
// types
import type { TEmbedHandler } from "@/types";
// local imports
import { EmbedExtensionConfig } from "./extension-config";

declare module "@tiptap/core" {
  interface Storage {
    // Only the document editor has embeds, so other editors have no entry.
    [CORE_EXTENSIONS.EMBED]?: Pick<TEmbedHandler, "canPreviewLink">;
  }
}

type TEmbedOptions = {
  renderComponent: TEmbedHandler["renderComponent"] | undefined;
  canPreviewLink: TEmbedHandler["canPreviewLink"];
};

function Embed(props: NodeViewProps & Pick<TEmbedOptions, "renderComponent">) {
  const { renderComponent } = props;
  const { attrs } = props.node;
  const url = readString(attrs, "url") ?? null;
  const width = readString(attrs, "width") ?? null;
  const height = readString(attrs, "height") ?? null;
  const title = readString(attrs, "title") ?? null;

  const onUrlChange = props.editor.isEditable ? (newUrl: string) => props.updateAttributes({ url: newUrl }) : undefined;
  const onShowAsLink = props.editor.isEditable
    ? () => {
        const position = props.getPos();
        if (position !== undefined) props.editor.commands.showEmbedAsLink(position);
      }
    : undefined;

  return (
    <NodeViewWrapper className="editor-embed-component my-2 block">
      <div contentEditable={false}>{renderComponent?.({ url, width, height, title, onUrlChange, onShowAsLink })}</div>
    </NodeViewWrapper>
  );
}

/**
 * The node stays registered even without a handler so a document editor that
 * cannot supply one still keeps the node in its schema rather than dropping it.
 */
export function EmbedExtension(handler: TEmbedHandler | undefined) {
  return EmbedExtensionConfig.extend<TEmbedOptions>({
    addOptions(this) {
      return {
        ...this.parent?.(),
        renderComponent: handler?.renderComponent,
        canPreviewLink: handler?.canPreviewLink,
      };
    },

    addStorage() {
      return { canPreviewLink: this.options.canPreviewLink };
    },

    addNodeView() {
      const { renderComponent } = this.options;
      return ReactNodeViewRenderer((props) => <Embed {...props} renderComponent={renderComponent} />);
    },
  });
}
