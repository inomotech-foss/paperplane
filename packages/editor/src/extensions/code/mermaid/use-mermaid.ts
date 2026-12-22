/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useId, useState, useSyncExternalStore } from "react";
// local imports
import { renderMermaid } from "./render";
import type { TMermaidTheme } from "./render";

const RENDER_DELAY_MS = 300;

const readTheme = (): TMermaidTheme => (document.documentElement.dataset.theme?.includes("dark") ? "dark" : "default");

const readServerTheme = (): TMermaidTheme => "default";

const subscribeToTheme = (onChange: () => void) => {
  const observer = new MutationObserver(onChange);
  observer.observe(document.documentElement, { attributeFilter: ["data-theme"] });
  return () => observer.disconnect();
};

type TMermaidResult = {
  /** The last diagram that rendered, kept while the source has an error. */
  svg: string | undefined;
  error: string | undefined;
};

/** The diagram for a Mermaid source, or nothing while `source` is undefined. */
export const useMermaid = (source: string | undefined): TMermaidResult => {
  const id = `mermaid-${useId().replace(/[^a-zA-Z0-9]/g, "")}`;
  const theme = useSyncExternalStore(subscribeToTheme, readTheme, readServerTheme);
  const [result, setResult] = useState<TMermaidResult>({ svg: undefined, error: undefined });
  const hasDiagram = result.svg !== undefined;

  useEffect(() => {
    if (!source?.trim()) return;
    let active = true;
    const render = async () => {
      try {
        const svg = await renderMermaid(id, source, theme);
        if (active) setResult({ svg, error: undefined });
      } catch (error) {
        const message = error instanceof Error ? error.message : String(error);
        if (active) setResult((previous) => ({ svg: previous.svg, error: message }));
      }
    };
    // Only typing has to wait; the first diagram should appear right away.
    const timer = setTimeout(() => void render(), hasDiagram ? RENDER_DELAY_MS : 0);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [hasDiagram, id, source, theme]);

  return source?.trim() ? result : { svg: undefined, error: undefined };
};
