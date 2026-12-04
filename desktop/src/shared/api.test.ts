import { describe, expect, it } from "vitest";

import { buildApiUrl, buildSseUrl } from "./api";

describe("api url helpers", () => {
  it("builds thumb url with token and skips undefined", () => {
    expect(buildApiUrl("http://127.0.0.1:9000", "/api/assets/a/thumb", "t")).toBe(
      "http://127.0.0.1:9000/api/assets/a/thumb?token=t",
    );
    expect(
      buildApiUrl("http://x", "/api/search", "t", { limit: 10, offset: undefined }),
    ).toBe("http://x/api/search?token=t&limit=10");
  });

  it("builds sse url", () => {
    expect(buildSseUrl("http://x", "t")).toBe("http://x/api/events?token=t");
  });
});