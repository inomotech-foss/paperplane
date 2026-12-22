/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";
import { parseOriginList } from "./origins";

describe("parseOriginList", () => {
  it("splits on commas, spaces and new lines", () => {
    expect(parseOriginList("https://miro.com, https://a.example\nhttp://b.example:8080").origins).toEqual([
      "https://miro.com",
      "https://a.example",
      "http://b.example:8080",
    ]);
  });

  it("reduces full addresses to their origin, once each", () => {
    expect(
      parseOriginList("https://contoso.sharepoint.com/sites/Team/a.pdf?web=1 https://Contoso.sharepoint.com/").origins
    ).toEqual(["https://contoso.sharepoint.com"]);
  });

  it("reports entries that are not an http(s) address", () => {
    expect(parseOriginList("miro.com javascript:alert(1) https://*.sharepoint.com https://miro.com")).toEqual({
      origins: ["https://miro.com"],
      invalid: ["miro.com", "javascript:alert(1)", "https://*.sharepoint.com"],
    });
  });

  it("reads an empty value as no origins", () => {
    expect(parseOriginList(" \n ")).toEqual({ origins: [], invalid: [] });
  });
});
