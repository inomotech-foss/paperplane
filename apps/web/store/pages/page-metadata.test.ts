/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";
import { approvalLine, classificationVariant, showsMetadataWidget } from "./page-metadata";

const formatDate = (value: string) => value.slice(0, 10);

describe("showsMetadataWidget", () => {
  it("always shows in projects with page approvals", () => {
    expect(showsMetadataWidget(true, { owner: null, classification: null })).toBe(true);
  });

  it("shows elsewhere only once something is set", () => {
    expect(showsMetadataWidget(false, { owner: null, classification: null })).toBe(false);
    expect(showsMetadataWidget(false, undefined)).toBe(false);
    expect(showsMetadataWidget(false, { owner: null, classification: { code: "internal", label: "Internal" } })).toBe(
      true
    );
  });
});

describe("approvalLine", () => {
  it("names the revision, the date and the approver", () => {
    const status = {
      in_force_kind: "approved" as const,
      approved_at: "2026-12-01T10:00:00Z",
      approved_by: "u1",
      legacy_note: "",
      revision: 2,
    };

    expect(approvalLine(status, "Nicolas", formatDate)).toBe("Rev 2, 2026-12-01, by Nicolas");
  });

  it("never calls a baseline approved", () => {
    const status = {
      in_force_kind: "baseline" as const,
      approved_at: null,
      approved_by: null,
      legacy_note: "Carried over from Confluence: approved by Roger Knecht, 03.11.2025",
      revision: 0,
    };

    expect(approvalLine(status, undefined, formatDate)).toBe(status.legacy_note);
  });

  it("says when nothing is in force", () => {
    expect(approvalLine(undefined, undefined, formatDate)).toBe("Not approved yet");
  });
});

describe("classificationVariant", () => {
  it("grows more urgent with the level", () => {
    expect(classificationVariant("public")).toBe("neutral");
    expect(classificationVariant("strictly_confidential")).toBe("danger");
  });
});
