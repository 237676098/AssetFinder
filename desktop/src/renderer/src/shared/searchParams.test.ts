import { describe, expect, it } from "vitest";

import { buildSearchBody } from "./searchParams";

describe("buildSearchBody", () => {
  it("omits empty query and null workspace", () => {
    expect(
      buildSearchBody({
        query: "",
        imageQueryId: null,
        weights: "image",
        kind: "all",
        workspaceId: null,
        onlyReady: false,
      }),
    ).toEqual({ filters: { kind: "all", only_ready: false }, limit: 100, offset: 0 });
  });

  it("includes text, image and weights", () => {
    expect(
      buildSearchBody({
        query: "火焰",
        imageQueryId: "q1",
        weights: "balanced",
        kind: "apng",
        workspaceId: "w1",
        onlyReady: true,
      }),
    ).toEqual({
      query: "火焰",
      image_query_id: "q1",
      weights: "balanced",
      filters: { kind: "apng", workspace_id: "w1", only_ready: true },
      limit: 100,
      offset: 0,
    });
  });
});