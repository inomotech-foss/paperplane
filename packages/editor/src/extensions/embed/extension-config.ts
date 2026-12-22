/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { getMarkRange, mergeAttributes, Node } from "@tiptap/core";
// constants
import { CORE_EXTENSIONS } from "@/constants/extension";
// helpers
import { readString } from "@plane/types";

declare module "@tiptap/core" {
  interface Commands<ReturnType> {
    [CORE_EXTENSIONS.EMBED]: {
      /** Replace the link at a position with an embed of its URL. */
      showLinkAsEmbed: (position: number) => ReturnType;
      /** Replace the embed at a position with a link to its URL. */
      showEmbedAsLink: (position: number) => ReturnType;
    };
  }
}

/**
 * A third-party page framed inline. Confluence's macros for Miro, iframe and
 * widget embeds all reduce to a URL and an optional size, which is what the
 * importer emits.
 */
export const EmbedExtensionConfig = Node.create({
  name: CORE_EXTENSIONS.EMBED,
  group: "block",
  atom: true,
  selectable: true,
  draggable: true,

  addAttributes() {
    return {
      url: { default: null },
      // Without an explicit parseHTML, Tiptap's default attribute parsing
      // coerces a purely-numeric string (height="400", the importer's shape)
      // into a JS number, which breaks callers typed to expect a string.
      width: { default: null, parseHTML: (element) => element.getAttribute("width") },
      height: { default: null, parseHTML: (element) => element.getAttribute("height") },
      // The link text, so that switching back to a link restores it.
      title: { default: null, parseHTML: (element) => element.getAttribute("title") },
    };
  },

  parseHTML() {
    return [{ tag: "embed-component" }];
  },

  renderHTML({ HTMLAttributes }) {
    return ["embed-component", mergeAttributes(HTMLAttributes)];
  },

  addCommands() {
    return {
      showLinkAsEmbed:
        (position) =>
        ({ state, tr, dispatch }) => {
          const linkType = state.schema.marks[CORE_EXTENSIONS.CUSTOM_LINK];
          const link = linkType && state.doc.nodeAt(position)?.marks.find((mark) => mark.type === linkType);
          const url = link && readString(link.attrs, "href");
          if (!linkType || !url) return false;
          const range = getMarkRange(state.doc.resolve(position), linkType, { href: url });
          if (!range) return false;

          const title = state.doc.textBetween(range.from, range.to);
          tr.replaceRangeWith(range.from, range.to, this.type.create({ url, title: title === url ? null : title }));
          if (!tr.docChanged) return false;
          dispatch?.(tr);
          return true;
        },

      showEmbedAsLink:
        (position) =>
        ({ state, tr, dispatch }) => {
          const embed = state.doc.nodeAt(position);
          const linkType = state.schema.marks[CORE_EXTENSIONS.CUSTOM_LINK];
          const paragraphType = state.schema.nodes[CORE_EXTENSIONS.PARAGRAPH];
          if (embed?.type !== this.type || !linkType || !paragraphType) return false;
          const url = readString(embed.attrs, "url");
          if (!url) return false;

          const text = state.schema.text(readString(embed.attrs, "title") || url, [linkType.create({ href: url })]);
          tr.replaceWith(position, position + embed.nodeSize, paragraphType.create(null, text));
          dispatch?.(tr);
          return true;
        },
    };
  },
});
