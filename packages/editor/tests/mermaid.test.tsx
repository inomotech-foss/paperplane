/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { Editor } from "@tiptap/core";
import { EditorContent } from "@tiptap/react";
import { act } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { CustomCodeBlockExtension } from "@/extensions/code";
import { MERMAID_TEMPLATE, secureDiagramLinks } from "@/extensions/code/mermaid/render";
import { CustomStarterKitExtension } from "@/extensions/starter-kit";
import { insertMermaidDiagram } from "@/helpers/editor-commands";

// jsdom has no SVG layout, which Mermaid needs to draw anything.
const mermaid = vi.hoisted(() => ({ initialize: vi.fn(), render: vi.fn() }));
vi.mock("mermaid", () => ({ default: mermaid }));

const BASE_URL = "https://paperplane.example/inomo/pages/1/";

const link = (href: string, attributes = "") => {
  const markup = secureDiagramLinks(`<svg><a xlink:href="${href}" ${attributes}><g></g></a></svg>`, BASE_URL);
  const container = document.createElement("div");
  container.innerHTML = markup;
  return container.querySelector("a");
};

describe("secureDiagramLinks", () => {
  it("keeps links inside the app in the tab", () => {
    for (const href of ["/inomo/pages/2/", "https://paperplane.example/inomo/pages/2/"]) {
      expect(link(href)?.getAttribute("href")).toBe("https://paperplane.example/inomo/pages/2/");
      expect(link(href)?.hasAttribute("target")).toBe(false);
    }
  });

  it("opens other links in a new tab without access to this one", () => {
    expect(link("https://example.com/")?.getAttribute("target")).toBe("_blank");
    expect(link("https://example.com/")?.getAttribute("rel")).toBe("noopener noreferrer");
    expect(link("/inomo/pages/2/", 'target="_blank"')?.getAttribute("target")).toBe("_blank");
  });

  it("removes links that are not web or mail addresses", () => {
    for (const href of ["javascript:alert(1)", "data:text/html,x", "file:///etc/passwd", "about:blank", ""]) {
      expect(link(href)?.hasAttribute("href")).toBe(false);
      expect(link(href)?.hasAttribute("xlink:href")).toBe(false);
    }
    expect(link("mailto:qm@example.com")?.getAttribute("href")).toBe("mailto:qm@example.com");
  });
});

describe("a mermaid code block", () => {
  let editor: Editor;
  let root: Root;
  let container: HTMLElement;

  beforeEach(() => {
    mermaid.render.mockResolvedValue({ svg: '<svg data-testid="diagram"></svg>' });
  });

  afterEach(() => {
    act(() => root.unmount());
    editor.destroy();
    container.remove();
    vi.clearAllMocks();
  });

  const mount = async (content: string, editable = true) => {
    editor = new Editor({
      editable,
      content,
      extensions: [CustomStarterKitExtension({ enableHistory: true }), CustomCodeBlockExtension],
    });
    container = document.createElement("div");
    document.body.append(container);
    root = createRoot(container);
    await act(async () => {
      root.render(<EditorContent editor={editor} />);
      await Promise.resolve();
    });
    await vi.waitFor(() => expect(container.querySelector(".code-block")).not.toBeNull());
  };

  const source = () => container.querySelector("pre");
  const diagram = () => container.querySelector("[data-testid=diagram]");
  const MERMAID = '<pre><code class="language-mermaid">flowchart LR\nA --&gt; B</code></pre><p>after</p>';

  it("shows readers the diagram in place of its source", async () => {
    await mount(MERMAID, false);
    await vi.waitFor(() => expect(diagram()).not.toBeNull());
    expect(mermaid.render).toHaveBeenCalledWith(expect.any(String), "flowchart LR\nA --> B");
    expect(mermaid.initialize).toHaveBeenCalledWith(expect.objectContaining({ securityLevel: "strict" }));
    expect(source()?.classList).toContain("hidden");
    expect(container.textContent).not.toContain("Edit diagram");
  });

  it("shows the source and the reason when the diagram has an error", async () => {
    mermaid.render.mockRejectedValue(new Error("Parse error on line 2"));
    await mount(MERMAID, false);
    await vi.waitFor(() => expect(container.querySelector("[role=alert]")?.textContent).toBe("Parse error on line 2"));
    expect(source()?.classList).not.toContain("hidden");
  });

  it("leaves other code blocks alone", async () => {
    await mount('<pre><code class="language-ts">const a = 1;</code></pre>');
    expect(mermaid.render).not.toHaveBeenCalled();
    expect(source()?.classList).not.toContain("hidden");
  });

  it("is inserted by the slash command as a plain fenced code block", async () => {
    await mount("<pre><code>x</code></pre><p></p>");
    const end = editor.state.doc.content.size - 1;
    editor.commands.setTextSelection(end);
    act(() => void insertMermaidDiagram(editor, { from: end, to: end }));
    const block = editor.state.doc.child(1);
    expect(block.type.name).toBe("codeBlock");
    expect(block.attrs.language).toBe("mermaid");
    expect(block.textContent).toBe(MERMAID_TEMPLATE);
    expect(editor.getHTML()).toContain('<code class="language-mermaid">flowchart LR\n');
  });
});
