/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";
import { getSharePointEmbedUrl, isSharePointUrl } from "./sharepoint";

const HOST = "https://contoso.sharepoint.com";
const FILE_ID = "1e1c9b1b-4ec0-41c7-977a-2ceb07270aad";
const byId = (site: string) => `${HOST}${site}/_layouts/15/embed.aspx?UniqueId=${FILE_ID}`;
const byPath = `${HOST}/sites/IMS/_layouts/15/embed.aspx?id=${encodeURIComponent("/sites/IMS/Freigegebene Dokumente/Org chart.pdf")}`;

const GUID_BYTES = [0x1b, 0x9b, 0x1c, 0x1e, 0xc0, 0x4e, 0xc7, 0x41, 0x97, 0x7a, 0x2c, 0xeb, 0x07, 0x27, 0x0a, 0xad];
const token = (...prefix: number[]) =>
  btoa(String.fromCharCode(...prefix, ...GUID_BYTES, ...Array.from({ length: 17 }, () => 1)))
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=/g, "");

describe("getSharePointEmbedUrl", () => {
  it.each([
    ["a file's address", `${HOST}/sites/IMS/Freigegebene%20Dokumente/Org%20chart.pdf`, byPath],
    [
      "a file opened from its library",
      `${HOST}/sites/IMS/Freigegebene%20Dokumente/Forms/AllItems.aspx?id=%2Fsites%2FIMS%2FFreigegebene%20Dokumente%2FOrg%20chart%2Epdf&parent=%2Fsites%2FIMS`,
      byPath,
    ],
    [
      "a link for people with access",
      `${HOST}/:b:/r/sites/IMS/Freigegebene%20Dokumente/Org%20chart.pdf?csf=1&web=1&e=a`,
      byPath,
    ],
    [
      "an Office file",
      `${HOST}/sites/IMS/_layouts/15/Doc.aspx?sourcedoc=%7B${FILE_ID}%7D&file=a.docx`,
      byId("/sites/IMS"),
    ],
    [
      "a shared Office file",
      `${HOST}/:w:/r/sites/IMS/_layouts/15/Doc.aspx?sourcedoc=%7B${FILE_ID}%7D`,
      byId("/sites/IMS"),
    ],
    ["a sharing link", `${HOST}/:b:/s/IMS/${token(0x21, 0)}?e=abc`, byId("/sites/IMS")],
    ["an older sharing link", `${HOST}/:b:/s/IMS/${token(0x11)}?e=abc`, byId("/sites/IMS")],
    ["a team's sharing link", `${HOST}/:x:/t/IMS/${token(0x21, 0)}`, byId("/teams/IMS")],
    ["a personal sharing link", `${HOST}/:b:/g/personal/jane/${token(0x21, 0)}`, byId("/personal/jane")],
    ["the viewer itself", byId("/sites/IMS"), byId("/sites/IMS")],
  ])("reads %s", (_, url, expected) => {
    expect(getSharePointEmbedUrl(url)).toBe(expected);
  });

  it.each([
    ["a site", `${HOST}/sites/IMS`],
    ["a site page", `${HOST}/sites/IMS/SitePages/Home.aspx`],
    ["a folder", `${HOST}/sites/IMS/Docs/Forms/AllItems.aspx?id=%2Fsites%2FIMS%2FDocs%2FISO_9001`],
    ["a shared folder", `${HOST}/:f:/s/IMS/${token(0x21, 0)}`],
    ["an unknown sharing token", `${HOST}/:b:/s/IMS/IQAAAAAAAAAAAAAAAAAAAAAAAAAA`],
    ["a malformed address", `${HOST}/sites/IMS/%E0%A4%A.pdf`],
    ["another host", "https://contoso.sharepoint.com.example.org/sites/IMS/a.pdf"],
    ["plain http", "http://contoso.sharepoint.com/sites/IMS/a.pdf"],
    ["no address", "Org chart.pdf"],
  ])("has no viewer for %s", (_, url) => {
    expect(getSharePointEmbedUrl(url)).toBeUndefined();
  });
});

describe("isSharePointUrl", () => {
  it("only accepts SharePoint Online hosts", () => {
    expect(isSharePointUrl(`${HOST}/sites/IMS`)).toBe(true);
    expect(isSharePointUrl("https://notsharepoint.com/sites/IMS")).toBe(false);
  });
});
