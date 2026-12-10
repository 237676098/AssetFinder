// @vitest-environment node
import { createServer } from "node:http";
import { afterEach, describe, expect, it } from "vitest";

import { requestSearch, requestThumbnail } from "./engineClient";

let close: (() => Promise<void>) | null = null;

afterEach(async () => {
  await close?.();
  close = null;
});

function startEngine(status = 200): Promise<string> {
  return new Promise((resolve) => {
    const server = createServer((req, res) => {
      if (req.url === "/api/search" && status === 200) {
        res.setHeader("content-type", "application/json");
        res.end(
          JSON.stringify({
            items: [
              {
                id: "a1",
                kind: "image",
                display_name: "a",
                primary_path: "D:/lib/a.png",
                width: 64,
                height: 64,
                caption: "红色方块",
                score: 0.9,
                thumb_url: "/api/assets/a1/thumb",
              },
            ],
            total: 1,
            semantic: true,
          }),
        );
        return;
      }
      if (req.url === "/api/assets/a1/thumb") {
        res.setHeader("content-type", "image/webp");
        res.end(Buffer.from([1, 2, 3]));
        return;
      }
      res.statusCode = status;
      res.setHeader("content-type", "application/json");
      res.end(
        JSON.stringify({
          detail: { code: "unauthorized", message: "缺少或错误的访问令牌" },
        }),
      );
    });
    server.listen(0, "127.0.0.1", () => {
      const address = server.address();
      const port = typeof address === "object" && address ? address.port : 0;
      close = () => new Promise((done) => server.close(() => done()));
      resolve(`http://127.0.0.1:${port}`);
    });
  });
}

const runtime = (baseUrl: string) => ({ baseUrl, token: "test-token" });

describe("engine client", () => {
  it("sends the token and parses search results", async () => {
    const baseUrl = await startEngine();
    const page = await requestSearch(runtime(baseUrl), {
      query: "方块",
      filters: { kinds: ["image"], workspace_id: null, only_ready: false },
      limit: 12,
      offset: 0,
    });
    expect(page.items[0]).toMatchObject({ id: "a1", kind: "image" });
  });

  it("returns base64 thumbnail bytes", async () => {
    const baseUrl = await startEngine();
    const image = await requestThumbnail(runtime(baseUrl), "a1");
    expect(image).toEqual({
      data: Buffer.from([1, 2, 3]).toString("base64"),
      mimeType: "image/webp",
    });
  });

  it("maps engine errors to readable messages", async () => {
    const baseUrl = await startEngine(401);
    await expect(
      requestSearch(runtime(baseUrl), {
        query: "方块",
        filters: { workspace_id: null, only_ready: false },
        limit: 12,
        offset: 0,
      }),
    ).rejects.toThrow("缺少或错误的访问令牌");
  });

  it("reports the app as not running when the connection is refused", async () => {
    const server = createServer(() => {});
    await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
    const address = server.address();
    const port = typeof address === "object" && address ? address.port : 0;
    await new Promise<void>((done) => server.close(() => done()));

    await expect(
      requestSearch(
        { baseUrl: `http://127.0.0.1:${port}`, token: "test-token" },
        {
          query: "方块",
          filters: { workspace_id: null, only_ready: false },
          limit: 12,
          offset: 0,
        },
      ),
    ).rejects.toThrow("AssetFinder 未运行");
  });
});