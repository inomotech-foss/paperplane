/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { TPageVersion } from "@plane/types";

/** Set while changes are highlighted; its value says what the version on screen is compared with. */
export const PAGE_VERSION_COMPARE_QUERY_PARAM = "compare";
/** The version param for the page as it is now, rather than a saved version. */
export const CURRENT_PAGE_VERSION = "current";

export const COMPARE_PREVIOUS = "previous";
export const COMPARE_IN_FORCE = "in_force";

/**
 * What the version on screen is compared with: the version saved before it, the version in force
 * (approved, else the baseline), or any saved version by id.
 */
export type TPageVersionCompareTarget = typeof COMPARE_PREVIOUS | typeof COMPARE_IN_FORCE | string;

const savedAt = (version: TPageVersion) => Date.parse(version.last_saved_at);

/**
 * The version saved immediately before the one being viewed. For the current page that is the
 * latest saved version.
 */
export const previousVersionId = (
  versions: TPageVersion[] | undefined,
  activeVersion: string | null
): string | null => {
  if (!versions || !activeVersion) return null;
  let limit = Number.POSITIVE_INFINITY;
  if (activeVersion !== CURRENT_PAGE_VERSION) {
    const active = versions.find((version) => version.id === activeVersion);
    if (!active) return null;
    limit = savedAt(active);
  }
  let previous: TPageVersion | null = null;
  for (const version of versions) {
    if (version.id === activeVersion || savedAt(version) >= limit) continue;
    if (!previous || savedAt(version) > savedAt(previous)) previous = version;
  }
  return previous?.id ?? null;
};

/**
 * The saved version to compare the one on screen with, or null when there is none or it would be
 * the version on screen itself.
 */
export const compareVersionId = (args: {
  target: TPageVersionCompareTarget | null;
  versions: TPageVersion[] | undefined;
  activeVersion: string | null;
  inForceVersionId: string | null | undefined;
}): string | null => {
  const { target, versions, activeVersion, inForceVersionId } = args;
  if (!target || !activeVersion) return null;
  let id: string | null;
  if (target === COMPARE_PREVIOUS) id = previousVersionId(versions, activeVersion);
  else if (target === COMPARE_IN_FORCE) id = inForceVersionId ?? null;
  else id = target;
  return id && id !== activeVersion ? id : null;
};
