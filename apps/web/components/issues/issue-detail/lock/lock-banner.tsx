/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { Lock } from "lucide-react";
// plane imports
import { Button } from "@makeplane/propel/components/button";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
import type { TWorkItemLock } from "@/services/issue/issue_lock.service";
// helpers
import { getApiErrorMessage } from "@/helpers/error.helper";

type Props = {
  lock: TWorkItemLock;
  /** Whether the lock sits on an ancestor (e.g. the invoice of this line) rather than this work item. */
  inherited: boolean;
  onUnlock: (reason?: string) => Promise<void>;
};

/** Who holds a locked work item and why; those the lock names can release it from here. */
export function WorkItemLockBanner(props: Props) {
  const { lock, inherited, onUnlock } = props;
  const { t } = useTranslation();
  const [isUnlocking, setIsUnlocking] = useState(false);
  // releasing someone else's lock asks for a reason, which is recorded in the activity
  const [reason, setReason] = useState<string | null>(null);

  const handleUnlock = async () => {
    if (!lock.can_edit && reason === null) {
      setReason("");
      return;
    }
    setIsUnlocking(true);
    try {
      await onUnlock(reason?.trim() || undefined);
      setReason(null);
    } catch (error) {
      setToast({
        type: "error",
        title: t("common.error.label"),
        message: getApiErrorMessage(error) ?? t("work_item_lock.unlock_error"),
      });
    } finally {
      setIsUnlocking(false);
    }
  };

  const holder = lock.locked_by_name;
  const label = inherited ? t("work_item_lock.locked_parent", { holder }) : t("work_item_lock.locked", { holder });

  return (
    <div
      role="status"
      className="flex items-center gap-2 rounded-md border border-subtle bg-layer-1 px-3 py-2 text-13 text-secondary"
    >
      <Lock className="size-3.5 flex-shrink-0 text-tertiary" />
      <span className="min-w-0 flex-1 truncate">
        <span className="font-medium text-primary">{label}</span>
        {lock.reason && <span> · {lock.reason}</span>}
        {!lock.can_edit && <span className="text-tertiary"> · {t("work_item_lock.read_only")}</span>}
      </span>
      {reason !== null && (
        <input
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter") void handleUnlock();
            if (event.key === "Escape") setReason(null);
          }}
          placeholder={t("work_item_lock.unlock_reason")}
          aria-label={t("work_item_lock.unlock_reason")}
          className="w-56 rounded-sm border border-subtle bg-surface-1 px-2 py-1 text-13 outline-none"
        />
      )}
      {lock.can_unlock && !inherited && (
        <Button
          variant="secondary"
          size="sm"
          stretch="auto"
          loading={isUnlocking}
          onClick={() => void handleUnlock()}
          label={t("work_item_lock.unlock")}
        />
      )}
    </div>
  );
}
