/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { Editor } from "@tiptap/core";
import { StarterKit } from "@tiptap/starter-kit";
import { act } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";
import { LinkPreview } from "@/components/links";
import { CustomLinkExtension } from "@/extensions/custom-link";
import { EmbedExtension } from "@/extensions/embed";

const PREVIEWABLE = "https://contoso.sharepoint.com/a.pdf";

let editor: Editor;
let root: Root;

afterEach(() => {
  act(() => root.unmount());
  editor.destroy();
});

const openPopover = (url: string, options: { editable?: boolean; embeds?: boolean } = {}) => {
  const { editable = true, embeds = true } = options;
  const embed = EmbedExtension({ renderComponent: () => null, canPreviewLink: (link) => link === PREVIEWABLE });
  editor = new Editor({
    element: document.createElement("div"),
    editable,
    content: `<p><a href="${url}">Org chart</a></p>`,
    extensions: [StarterKit.configure({ link: false }), CustomLinkExtension, ...(embeds ? [embed] : [])],
  });
  const closeLinkView = vi.fn();
  const container = document.createElement("div");
  root = createRoot(container);
  act(() =>
    root.render(<LinkPreview viewProps={{ editor, from: 1, to: 10, url, closeLinkView }} switchView={vi.fn()} />)
  );
  const button = [...container.querySelectorAll("button")].find((item) => item.textContent === "Show as preview");
  return { button, closeLinkView };
};

describe("LinkPreview", () => {
  it("switches a link that can be previewed to an embed", () => {
    const { button, closeLinkView } = openPopover(PREVIEWABLE);
    act(() => button?.click());
    expect(editor.getHTML()).toContain(`<embed-component url="${PREVIEWABLE}" title="Org chart">`);
    expect(closeLinkView).toHaveBeenCalledOnce();
  });

  it("does not offer it for other links, readers or editors without embeds", () => {
    expect(openPopover("https://example.com/a.pdf").button).toBeUndefined();
    expect(openPopover(PREVIEWABLE, { editable: false }).button).toBeUndefined();
    expect(openPopover(PREVIEWABLE, { embeds: false }).button).toBeUndefined();
  });
});
