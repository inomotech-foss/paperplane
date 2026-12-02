/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { PAGE_NAVIGATION_PANE_TABS_QUERY_PARAM, PAGE_NAVIGATION_PANE_VERSION_QUERY_PARAM } from "../navigation-pane";
import { COMPARE_IN_FORCE, CURRENT_PAGE_VERSION, PAGE_VERSION_COMPARE_QUERY_PARAM } from "../version/compare";

/**
 * Query params that open version history on a version, by default the page as it is now, with its
 * changes against the version in force (approved, else the baseline) highlighted.
 */
export const changesSinceInForceParams = (version: string = CURRENT_PAGE_VERSION): Record<string, string> => ({
  [PAGE_NAVIGATION_PANE_TABS_QUERY_PARAM]: "info",
  [PAGE_NAVIGATION_PANE_VERSION_QUERY_PARAM]: version,
  [PAGE_VERSION_COMPARE_QUERY_PARAM]: COMPARE_IN_FORCE,
});
