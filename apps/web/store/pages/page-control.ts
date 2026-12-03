/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

type TPageControl = {
  frozenAt: string | null;
  managedBy: string | null;
  isOwner: boolean;
  isProjectAdmin: boolean;
};

/**
 * Whether the user may lock or unlock the page, as the API decides it (apps/api/plane/utils/page_control.py):
 * a snapshot stays locked, and a managed page's lock belongs to its bot, so only a project admin takes it back.
 */
export function canLockPage({ frozenAt, managedBy, isOwner, isProjectAdmin }: TPageControl): boolean {
  if (frozenAt) return false;
  if (managedBy) return isProjectAdmin;
  return isOwner || isProjectAdmin;
}
