/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { TNotification } from "@plane/types";

// Set by the API (REVIEW_REQUESTED_SENDER in plane/utils/page_approval.py).
const REVIEW_REQUESTED_SENDER = "in_app:page:review_requested";

export function PageNotificationContent({ notification }: { notification: TNotification }) {
  const { triggered_by_details: triggeredBy } = notification;
  const actorName = triggeredBy?.is_bot ? triggeredBy.first_name : triggeredBy?.display_name;
  const action =
    notification.sender === REVIEW_REQUESTED_SENDER
      ? "requested your review"
      : `mentioned you${notification.data?.comment ? " in a comment" : ""}`;
  const preview = notification.message_stripped;

  return (
    <>
      <span className="font-medium text-primary">{actorName} </span>
      <span className="text-tertiary">{action}</span>
      {preview ? <span className="text-tertiary">: {preview}</span> : "."}
    </>
  );
}
