// SPDX-License-Identifier: AGPL-3.0-only
// See the LICENSE file for details.

import { beforeEach, describe, expect, it, vi } from "vitest";
import { PageQuizService } from "./page-quiz.service";

const http = vi.hoisted(() => ({ requests: [] as Request[], next: (): Response => new Response(null) }));

vi.mock("@/services/api-client", async () => {
  const { createApiClient } = await import("@plane/services");
  return {
    apiClient: createApiClient("https://api.test", {
      fetch: (request: Request) => {
        http.requests.push(request);
        return Promise.resolve(http.next());
      },
    }),
  };
});

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

const BASE = "/api/workspaces/ws/projects/p1/pages/pg/quizzes/b1/";

const attempt = {
  id: "a1",
  page: "pg",
  block_id: "b1",
  kind: "quiz",
  user: "u1",
  user_display: "Ada <ada@example.com>",
  version: "v1",
  in_force_kind: "approved",
  revision: 2,
  key_revision: 1,
  answers: { q1: "o1", q2: 7 },
  wrong: ["q1", null],
  score: 1,
  total: 2,
  pass_mark: 2,
  passed: false,
  created_at: "2027-01-12T09:00:00Z",
};

describe("PageQuizService", () => {
  beforeEach(() => {
    http.requests = [];
  });

  it("reads the reader's state and keeps only well-formed answers", async () => {
    http.next = () => json({ block_id: "b1", kind: "quiz", my_last_attempt: attempt });

    const state = await new PageQuizService().getState("ws", "p1", "pg", "b1");

    expect(new URL(http.requests[0].url).pathname).toBe(BASE);
    expect(state.my_last_attempt?.answers).toEqual({ q1: "o1" });
    expect(state.my_last_attempt?.wrong).toEqual(["q1"]);
  });

  it("posts an attempt with the version the reader saw", async () => {
    http.next = () => json(attempt, 201);

    const result = await new PageQuizService().submitAttempt("ws", "p1", "pg", "b1", {
      versionId: "v1",
      answers: { q1: "o1", q2: "o3" },
    });

    const [request] = http.requests;
    expect(request.method).toBe("POST");
    expect(new URL(request.url).pathname).toBe(`${BASE}attempts/`);
    expect(await request.json()).toEqual({ version_id: "v1", answers: { q1: "o1", q2: "o3" } });
    expect(result.passed).toBe(false);
  });

  it("saves the key and the expected people with PUT", async () => {
    const key = {
      id: "k2",
      block_id: "b1",
      revision: 2,
      answers: { q1: "o2" },
      expected_users: ["u1", "u2"],
      created_by: "u9",
      created_at: "2027-01-12T09:00:00Z",
    };
    http.next = () =>
      json({ block_id: "b1", kind: "quiz", key, key_complete: true, draft_key_complete: true, history: [] });

    const state = await new PageQuizService().setKey("ws", "p1", "pg", "b1", {
      answers: { q1: "o2" },
      expected_users: ["u1", "u2"],
    });

    const [request] = http.requests;
    expect(request.method).toBe("PUT");
    expect(new URL(request.url).pathname).toBe(`${BASE}key/`);
    expect(await request.json()).toEqual({ answers: { q1: "o2" }, expected_users: ["u1", "u2"] });
    expect(state.key?.expected_users).toEqual(["u1", "u2"]);
  });

  it("reads everyone's status", async () => {
    http.next = () => json([{ user_id: "u1", status: "missing", attempts: 0 }]);

    const rows = await new PageQuizService().getStatus("ws", "p1", "pg", "b1");

    expect(new URL(http.requests[0].url).pathname).toBe(`${BASE}status/`);
    expect(rows).toHaveLength(1);
  });
});
