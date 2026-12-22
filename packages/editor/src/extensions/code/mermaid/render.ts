/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { Mermaid } from "mermaid";

/** The code block language that is shown as a diagram. */
export const MERMAID_LANGUAGE = "mermaid";

/** What the slash command inserts, so the block opens as a diagram and not as an error. */
export const MERMAID_TEMPLATE = "flowchart LR\n  A[Start] --> B[Next step]\n  B --> C[Done]";

export type TMermaidTheme = "default" | "dark";

const LINK_PROTOCOLS = new Set(["http:", "https:", "mailto:"]);
const XLINK_NAMESPACE = "http://www.w3.org/1999/xlink";

let mermaidPromise: Promise<Mermaid> | undefined;

/** Mermaid is large, so it is only fetched once a page shows a diagram. */
const loadMermaid = (): Promise<Mermaid> => {
  mermaidPromise ??= import("mermaid").then(
    (module) => module.default,
    (error: unknown) => {
      // A failed chunk download must not disable diagrams until the next reload.
      mermaidPromise = undefined;
      throw error;
    }
  );
  return mermaidPromise;
};

/**
 * Leaves only web and mail links on the boxes. Links inside the app stay in the
 * tab, like any other navigation; everything else opens in a new one.
 */
export const secureDiagramLinks = (svg: string, baseUrl: string): string => {
  const template = document.createElement("template");
  template.innerHTML = svg;
  for (const anchor of template.content.querySelectorAll("a")) {
    const href = anchor.getAttribute("href") ?? anchor.getAttribute("xlink:href") ?? "";
    anchor.removeAttribute("xlink:href");
    anchor.removeAttributeNS(XLINK_NAMESPACE, "href");
    anchor.removeAttribute("href");
    const url = href && URL.canParse(href, baseUrl) ? new URL(href, baseUrl) : undefined;
    if (!url || !LINK_PROTOCOLS.has(url.protocol)) {
      anchor.removeAttribute("target");
      continue;
    }
    anchor.setAttribute("href", url.href);
    if (url.origin === new URL(baseUrl).origin && anchor.getAttribute("target") !== "_blank") {
      anchor.removeAttribute("target");
    } else {
      anchor.setAttribute("target", "_blank");
      anchor.setAttribute("rel", "noopener noreferrer");
    }
  }
  return template.innerHTML;
};

/**
 * Renders the source to SVG markup, or throws Mermaid's parse error.
 *
 * `strict` makes Mermaid sanitise its output and ignore `click` callbacks; links
 * survive it. The source can carry its own configuration, so the keys that
 * could undo this, or bring in raw CSS, are locked.
 */
export const renderMermaid = async (id: string, source: string, theme: TMermaidTheme): Promise<string> => {
  const mermaid = await loadMermaid();
  mermaid.initialize({
    startOnLoad: false,
    securityLevel: "strict",
    secure: ["secure", "securityLevel", "startOnLoad", "maxTextSize", "maxEdges", "suppressErrorRendering", "themeCSS"],
    suppressErrorRendering: true,
    // Labels as SVG text: HTML labels would pick up the editor's paragraph
    // styles after being measured without them, and get cut off.
    htmlLabels: false,
    theme,
  });
  const { svg } = await mermaid.render(id, source);
  return secureDiagramLinks(svg, window.location.href);
};
