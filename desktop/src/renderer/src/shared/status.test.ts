import { describe, expect, it } from "vitest";

import { mergeIndexStatus } from "./status";

describe("mergeIndexStatus", () => {
  it("merges progress into status", () => {
    const prev = { running: true, paused: false, workspace_id: "w", done: 1, total: 9 };
    expect(
      mergeIndexStatus(prev, {
        type: "index_progress",
        data: { done: 4, total: 9 },
      }),
    ).toEqual({ ...prev, done: 4 });
  });

  it("ignores unrelated events", () => {
    const prev = { running: false, paused: false, workspace_id: null, done: 0, total: 0 };
    expect(
      mergeIndexStatus(prev, { type: "model_progress", data: { done: 1 } }),
    ).toEqual(prev);
  });
});