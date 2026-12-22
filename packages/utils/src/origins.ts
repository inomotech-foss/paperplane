/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

/**
 * Reads a comma and/or whitespace separated list of web addresses as origins.
 * A full address counts as its origin, so a pasted link to a page works too.
 * Entries that are not an http(s) address are returned in `invalid`.
 */
export function parseOriginList(value: string): { origins: string[]; invalid: string[] } {
  const origins = new Set<string>();
  const invalid: string[] = [];
  for (const entry of value.split(/[\s,]+/).filter(Boolean)) {
    const origin = getHttpOrigin(entry);
    if (origin) origins.add(origin);
    else invalid.push(entry);
  }
  return { origins: [...origins], invalid };
}

function getHttpOrigin(value: string): string | undefined {
  // The URL parser accepts "https:host" and wildcard hosts, neither of which is an origin a page can have.
  if (!/^https?:\/\/[^*]+$/i.test(value)) return undefined;
  try {
    return new URL(value).origin;
  } catch {
    return undefined;
  }
}
