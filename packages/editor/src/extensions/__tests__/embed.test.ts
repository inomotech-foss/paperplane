/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { Editor } from "@tiptap/core";
import { StarterKit } from "@tiptap/starter-kit";
import { afterEach, describe, expect, it } from "vitest";
import { CustomLinkExtension } from "../custom-link";
import { EmbedExtensionConfig } from "../embed/extension-config";

const URL = "https://contoso.sharepoint.com/a.pdf";

let editor: Editor;

afterEach(() => editor.destroy());

const createEditor = (content: string) => {
  editor = new Editor({
    element: document.createElement("div"),
    content,
    extensions: [StarterKit.configure({ link: false }), CustomLinkExtension, EmbedExtensionConfig],
  });
};

const outline = () =>
  editor.state.doc.content.content
    .filter((node) => node.type.name !== "paragraph" || node.content.size > 0)
    .map((node) => (node.type.name === "paragraph" ? node.textContent : [node.attrs.url, node.attrs.title]));

describe("switching between a link and an embed", () => {
  it("replaces a link that is alone in its paragraph", () => {
    createEditor(`<p>before</p><p><a href="${URL}">Org chart</a></p><p>after</p>`);
    expect(editor.commands.showLinkAsEmbed(9)).toBe(true);
    expect(outline()).toEqual(["before", [URL, "Org chart"], "after"]);
    expect(editor.state.doc.childCount).toBe(3);
  });

  it("splits the text around a link and takes in all of a partly bold link", () => {
    createEditor(`<p>See <a href="${URL}">Org <strong>chart</strong></a> here</p>`);
    expect(editor.commands.showLinkAsEmbed(5)).toBe(true);
    expect(outline()).toEqual(["See ", [URL, "Org chart"], " here"]);
  });

  it("restores the link and its text", () => {
    createEditor(`<p><a href="${URL}">Org chart</a></p>`);
    editor.commands.showLinkAsEmbed(1);
    expect(editor.commands.showEmbedAsLink(0)).toBe(true);
    expect(outline()).toEqual(["Org chart"]);
    expect(editor.getHTML()).toContain(`href="${URL}"`);
  });

  it("uses the address as text when the link had none of its own", () => {
    createEditor(`<p><a href="${URL}">${URL}</a></p>`);
    editor.commands.showLinkAsEmbed(1);
    expect(outline()).toEqual([[URL, null]]);
    editor.commands.showEmbedAsLink(0);
    expect(outline()).toEqual([URL]);
  });

  it("does nothing where there is no link", () => {
    createEditor("<p>text</p>");
    expect(editor.commands.showLinkAsEmbed(1)).toBe(false);
  });
});
