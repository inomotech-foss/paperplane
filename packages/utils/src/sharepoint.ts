/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

const GUID_PATTERN = /^\{?([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\}?$/i;
// SharePoint's file ids are random (version 4) GUIDs, which tells a decoded id
// from a sharing token of a shape we do not know.
const RANDOM_GUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
// "/:b:/s/<site>/<token>" and the like: a type letter, then how the rest reads.
const SHARING_LINK_PATTERN = /^\/:([a-z]):\/([a-z])(\/.*)$/i;
const SITE_COLLECTIONS = new Set(["sites", "teams", "personal"]);
const FILE_EXTENSION_PATTERN = /\.(?!aspx$)[a-z0-9]{1,8}$/i;

const parseUrl = (url: string): URL | undefined => {
  try {
    const parsed = new URL(url);
    return parsed.protocol === "https:" && parsed.hostname.endsWith(".sharepoint.com") ? parsed : undefined;
  } catch {
    return undefined;
  }
};

const decodePath = (path: string): string | undefined => {
  try {
    return decodeURIComponent(path);
  } catch {
    return undefined;
  }
};

/** The site a server-relative path is in, e.g. "/sites/IMS", or "" for the root site. */
const getSitePath = (path: string): string => {
  const [collection, site] = path.split("/").filter(Boolean);
  return collection && site && SITE_COLLECTIONS.has(collection.toLowerCase()) ? `/${collection}/${site}` : "";
};

/**
 * A sharing token starts with one version byte ("E…") or two ("IQ…"), followed by
 * the file's GUID in the little-endian layout Windows uses.
 */
const readFileIdFromToken = (token: string): string | undefined => {
  let bytes: number[];
  try {
    bytes = Array.from(atob(token.slice(0, 24).replace(/-/g, "+").replace(/_/g, "/")), (char) => char.charCodeAt(0));
  } catch {
    return undefined;
  }
  const start = token.startsWith("IQ") ? 2 : 1;
  const hex = bytes.slice(start, start + 16).map((byte) => byte.toString(16).padStart(2, "0"));
  if (hex.length < 16) return undefined;
  const group = (from: number, to: number) => hex.slice(from, to).join("");
  const reversed = (from: number, to: number) => hex.slice(from, to).toReversed().join("");
  const id = [reversed(0, 4), reversed(4, 6), reversed(6, 8), group(8, 10), group(10, 16)].join("-");
  return RANDOM_GUID_PATTERN.test(id) ? id : undefined;
};

export const isSharePointUrl = (url: string): boolean => parseUrl(url) !== undefined;

/**
 * The address of SharePoint's own viewer for the file a link points to, or
 * undefined when the link is not to a single file. Every other SharePoint page
 * refuses to be framed by another site; this viewer allows it, and shows the file
 * with the reader's own Microsoft session and permissions.
 */
export const getSharePointEmbedUrl = (url: string): string | undefined => {
  const parsed = parseUrl(url);
  if (!parsed) return undefined;

  const viewer = (sitePath: string, parameter: "UniqueId" | "id", value: string) =>
    `${parsed.origin}${encodeURI(sitePath)}/_layouts/15/embed.aspx?${parameter}=${encodeURIComponent(value)}`;

  let path = decodePath(parsed.pathname);
  if (path === undefined) return undefined;

  const sharingLink = SHARING_LINK_PATTERN.exec(path);
  if (sharingLink) {
    const [, type, form, rest = ""] = sharingLink;
    if (type === "f") return undefined;
    if (form === "r") {
      // The rest is the file's ordinary path.
      path = rest;
    } else {
      const segments = rest.split("/").filter(Boolean);
      const fileId = readFileIdFromToken(segments.pop() ?? "");
      if (!fileId) return undefined;
      const collection = form === "s" ? "/sites" : form === "t" ? "/teams" : "";
      return viewer(getSitePath(`${collection}/${segments.join("/")}`), "UniqueId", fileId);
    }
  }

  const parameters = new Map([...parsed.searchParams].map(([key, value]) => [key.toLowerCase(), value]));

  // Office files open as Doc.aspx?sourcedoc={GUID}; the viewer itself uses UniqueId.
  const fileId = GUID_PATTERN.exec(parameters.get("sourcedoc") ?? parameters.get("uniqueid") ?? "")?.[1];
  if (fileId) return viewer(getSitePath(path), "UniqueId", fileId);

  // A file opened from a library keeps the library's address and names the file in "id".
  const filePath = parameters.get("id") ?? path;
  if (!filePath.startsWith("/") || !FILE_EXTENSION_PATTERN.test(filePath)) return undefined;
  return viewer(getSitePath(filePath), "id", filePath);
};
