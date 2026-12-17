/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { mergeAttributes, Node } from "@tiptap/core";
// constants
import { CORE_EXTENSIONS } from "@/constants/extension";
// types
import type { TQueryBlockKind, TQueryBlockScope } from "@/types";

export const DEFAULT_QUERY_BLOCK_KIND: TQueryBlockKind = "recent";
export const DEFAULT_QUERY_BLOCK_SCOPE: TQueryBlockScope = "page";
export const MAX_QUERY_BLOCK_DEPTH = 20;

export const QUERY_BLOCK_KINDS: readonly TQueryBlockKind[] = [
  "tree",
  "index",
  "recent",
  "search",
  "contributors",
  "by-label",
  "label-list",
  "page-properties",
  "task-report",
  "decision-report",
  // who has confirmed or passed the acknowledgement and quiz blocks of the pages
  "acknowledgement-report",
  // the content of the page named by `root-page-id`, shown read-only in place
  "include",
];
export const QUERY_BLOCK_SCOPES: readonly TQueryBlockScope[] = ["page", "project", "workspace"];

function pick(value: string | null, allowed: readonly string[], fallback: string) {
  return value && allowed.includes(value) ? value : fallback;
}

function optionalNumber(value: string | null, max: number) {
  const parsed = Number(value);
  if (!value || !Number.isFinite(parsed) || parsed < 1) return null;
  return Math.min(Math.trunc(parsed), max);
}

/**
 * A live listing of pages, whose `kind` picks the query. Attributes are flat
 * strings rather than one JSON blob so the API sanitiser can allow them by
 * name, and so nothing has to survive quote escaping through the HTML and
 * Y.js round-trips.
 */
export const QueryBlockExtensionConfig = Node.create({
  name: CORE_EXTENSIONS.QUERY_BLOCK,
  group: "block",
  atom: true,
  selectable: true,
  draggable: true,

  addAttributes() {
    return {
      kind: {
        default: DEFAULT_QUERY_BLOCK_KIND,
        parseHTML: (element) => pick(element.getAttribute("kind"), QUERY_BLOCK_KINDS, DEFAULT_QUERY_BLOCK_KIND),
      },
      scope: {
        default: DEFAULT_QUERY_BLOCK_SCOPE,
        parseHTML: (element) => pick(element.getAttribute("scope"), QUERY_BLOCK_SCOPES, DEFAULT_QUERY_BLOCK_SCOPE),
      },
      "root-page-id": {
        default: null,
      },
      depth: {
        default: null,
        parseHTML: (element) => optionalNumber(element.getAttribute("depth"), MAX_QUERY_BLOCK_DEPTH),
      },
      limit: {
        default: null,
        parseHTML: (element) => optionalNumber(element.getAttribute("limit"), Number.MAX_SAFE_INTEGER),
      },
      sort: {
        default: null,
      },
      reverse: {
        default: null,
      },
      labels: {
        default: null,
      },
      placeholder: {
        default: null,
      },
      columns: {
        default: null,
      },
      status: {
        default: null,
      },
    };
  },

  parseHTML() {
    return [{ tag: "query-block-component" }];
  },

  renderHTML({ HTMLAttributes }) {
    return ["query-block-component", mergeAttributes(HTMLAttributes)];
  },
});
