// SPDX-License-Identifier: AGPL-3.0-only
// See the LICENSE file for details.

import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { TNotification } from "@plane/types";
import { PageNotificationContent } from "./page-content";

const notification = (overrides: Partial<TNotification>): TNotification => ({
  id: "n1",
  title: undefined,
  data: {},
  entity_identifier: "p1",
  entity_name: "page",
  message_html: undefined,
  message: null,
  message_stripped: null,
  sender: "in_app:page:mentioned",
  receiver: undefined,
  triggered_by: "u1",
  triggered_by_details: {
    id: "u1",
    avatar_url: null,
    display_name: "Member",
    first_name: "Member",
    last_name: "",
    is_bot: false,
  },
  read_at: null,
  archived_at: null,
  snoozed_till: null,
  workspace: undefined,
  project: null,
  created_at: undefined,
  updated_at: undefined,
  created_by: null,
  updated_by: null,
  ...overrides,
});

const text = (overrides: Partial<TNotification>) =>
  render(
    <p>
      <PageNotificationContent notification={notification(overrides)} />
    </p>
  ).container.textContent;

describe("PageNotificationContent", () => {
  it("words a review request", () => {
    const sender = "in_app:page:review_requested";
    expect(text({ sender })).toBe("Member requested your review.");
    expect(text({ sender, message_stripped: "check section 2" })).toBe("Member requested your review: check section 2");
  });

  it("words a mention on the page and in a comment", () => {
    expect(text({})).toBe("Member mentioned you.");
    expect(text({ data: { comment: { id: "c1" } } })).toBe("Member mentioned you in a comment.");
  });
});
