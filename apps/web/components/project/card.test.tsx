// SPDX-License-Identifier: AGPL-3.0-only
// See the LICENSE file for details.

import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { EUserPermissions } from "@plane/constants";
import type { IProject } from "@plane/types";
import { findNestedInteractive } from "@/lib/testing/nested-interactive";
import { findLinkOffsetParents, findStackingTraps } from "@/lib/testing/stacking";
import { ProjectCard } from "./card";

vi.mock("next/navigation", () => ({ useParams: () => ({ workspaceSlug: "ws" }) }));
vi.mock("@/hooks/store/use-member", () => ({
  useMember: () => ({ getUserDetails: (id: string) => ({ id, display_name: id, avatar_url: "" }) }),
}));
vi.mock("@/hooks/store/use-project", () => ({
  useProject: () => ({ addProjectToFavorites: vi.fn(), removeProjectFromFavorites: vi.fn() }),
}));
// The workspace role the permission check answers for: admin unless a test says otherwise.
const permissions = vi.hoisted(() => ({ workspaceRole: 20 }));
vi.mock("@/hooks/store/user", () => ({
  useUserPermissions: () => ({
    allowPermissions: (roles: number[]) => roles.includes(permissions.workspaceRole),
  }),
}));
vi.mock("@/hooks/use-app-router", () => ({ useAppRouter: () => ({ push: vi.fn() }) }));
// Logo polls for a font on a timer that outlives the jsdom environment
vi.mock("@plane/blocks/emoji-icon-picker", () => ({ Logo: () => null }));
vi.mock("./delete-project-modal", () => ({ DeleteProjectModal: () => null }));
vi.mock("./archive-restore-modal", () => ({ ArchiveRestoreProjectModal: () => null }));
vi.mock("./join-project-modal", () => ({
  JoinProjectModal: ({ isOpen }: { isOpen: boolean }) => (isOpen ? <dialog open>join</dialog> : null),
}));

const baseProject: IProject = {
  id: "p1",
  name: "Demo",
  identifier: "DEMO",
  sort_order: null,
  logo_props: { in_use: "emoji", emoji: { value: "1f680" } },
  archived_at: null,
  workspace: "ws",
  cycle_view: true,
  issue_views_view: true,
  module_view: true,
  page_view: true,
  issue_view: true,
  inbox_view: false,
  network: 2,
  created_at: "2026-01-01T00:00:00Z",
  members: ["u1", "u2"],
  is_favorite: false,
};

const renderCard = (overrides: Partial<IProject>) => {
  return render(
    <MemoryRouter>
      <ProjectCard project={{ ...baseProject, ...overrides }} />
    </MemoryRouter>
  );
};

describe("ProjectCard", () => {
  afterEach(() => {
    permissions.workspaceRole = EUserPermissions.ADMIN;
  });

  it.each([
    ["admin", { member_role: EUserPermissions.ADMIN }],
    ["guest", { member_role: EUserPermissions.GUEST }],
    ["non-member", { member_role: null }],
    ["archived", { member_role: EUserPermissions.ADMIN, archived_at: "2026-02-01T00:00:00Z" }],
  ])("renders no nested interactive elements for an %s", (_, overrides) => {
    const { container } = renderCard(overrides);
    expect(findNestedInteractive(container)).toEqual([]);
  });

  it("links the card and the settings action to their own targets", () => {
    renderCard({ member_role: EUserPermissions.ADMIN });
    expect(screen.getByRole("link", { name: "Demo" }).getAttribute("href")).toBe("/ws/projects/p1/");
    expect(screen.getByRole("link", { name: "Settings" }).getAttribute("href")).toBe("/ws/settings/projects/p1/");
    expect(screen.getByRole("button", { name: "Copy link" })).toBeTruthy();
  });

  it("opens the join modal from the join button", () => {
    renderCard({ member_role: null });
    fireEvent.click(screen.getByRole("button", { name: "Join" }));
    expect(screen.getByRole("dialog")).toBeTruthy();
  });

  it("links the card to the project for a member", () => {
    renderCard({ member_role: EUserPermissions.MEMBER });
    expect(fireEvent.click(screen.getByRole("link", { name: "Demo" }))).toBe(false);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("gives a non-member no project link and opens the join modal from the card", () => {
    const { container } = renderCard({ member_role: null });
    expect(screen.queryByRole("link", { name: "Demo" })).toBeNull();
    const cardTarget = container.querySelector("button[aria-hidden='true']");
    expect(cardTarget?.getAttribute("tabindex")).toBe("-1");
    if (cardTarget) fireEvent.click(cardTarget);
    expect(screen.getByRole("dialog")).toBeTruthy();
  });

  it("keeps the archived card link from navigating", () => {
    renderCard({ member_role: EUserPermissions.ADMIN, archived_at: "2026-02-01T00:00:00Z" });
    expect(fireEvent.click(screen.getByRole("link", { name: "Demo" }))).toBe(false);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it.each([
    ["admin", { member_role: EUserPermissions.ADMIN }, ["Copy link"]],
    ["non-member", { member_role: null }, ["Join"]],
    ["archived", { member_role: EUserPermissions.ADMIN, archived_at: "2026-02-01T00:00:00Z" }, ["Restore", "Delete"]],
  ])("keeps the %s card actions above the card link", (_, overrides, actions) => {
    renderCard(overrides);
    const card = screen.getByRole("button", { name: actions[0] }).closest(".isolate");
    expect(card?.classList.contains("isolate")).toBe(true);
    for (const name of actions) {
      const raised = screen.getByRole("button", { name }).closest(".z-2");
      expect(raised).not.toBeNull();
      expect(card?.contains(raised)).toBe(true);
    }
    if (card) {
      expect(findStackingTraps(card)).toEqual([]);
      expect(findLinkOffsetParents(card)).toEqual([]);
    }
  });

  describe("archived project actions", () => {
    const archived = { archived_at: "2026-02-01T00:00:00Z" };

    it.each([
      ["a project admin", EUserPermissions.MEMBER, EUserPermissions.ADMIN],
      ["a workspace admin who is not a project member", EUserPermissions.ADMIN, null],
      ["a workspace admin who is a project member", EUserPermissions.ADMIN, EUserPermissions.MEMBER],
    ])("offers restore and delete to %s", (_, workspaceRole, memberRole) => {
      permissions.workspaceRole = workspaceRole;
      renderCard({ ...archived, member_role: memberRole });
      expect(screen.getByRole("button", { name: "Restore" })).toBeTruthy();
      expect(screen.getByRole("button", { name: "Delete" })).toBeTruthy();
      expect(screen.queryByRole("button", { name: "Join" })).toBeNull();
    });

    it.each([
      ["a project member", EUserPermissions.MEMBER, EUserPermissions.MEMBER],
      ["a workspace member who is not a project member", EUserPermissions.MEMBER, null],
      ["a workspace guest who is not a project member", EUserPermissions.GUEST, null],
      ["a project guest", EUserPermissions.GUEST, EUserPermissions.GUEST],
    ])("offers no restore or delete to %s", (_, workspaceRole, memberRole) => {
      permissions.workspaceRole = workspaceRole;
      renderCard({ ...archived, member_role: memberRole });
      expect(screen.queryByRole("button", { name: "Restore" })).toBeNull();
      expect(screen.queryByRole("button", { name: "Delete" })).toBeNull();
    });
  });
});
