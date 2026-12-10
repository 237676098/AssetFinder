// @vitest-environment node
import { createServer as createHttpServer } from "node:http";
import { mkdtemp, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { InMemoryTransport } from "@modelcontextprotocol/sdk/inMemory.js";

import { createServer, normalizeKinds } from "./server";

const cleanups: Array<() => Promise<void>> = [];

afterEach(async () => {
  for (const cleanup of cleanups.splice(0).reverse()) {
    await cleanup();
  }
});

interface HarnessOptions {
  thumbStatus?: number;
  extraItem?: boolean;
}

async function harness(options: HarnessOptions = {}): Promise<Client> {
  const items = [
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
    ...(options.extraItem
      ? [
          {
            id: "a2",
            kind: "image",
            display_name: "b",
            primary_path: "D:/lib/b.png",
            width: 64,
            height: 64,
            caption: "蓝色方块",
            score: 0.8,
            thumb_url: "/api/assets/a2/thumb",
          },
        ]
      : []),
  ];

  const engine = createHttpServer((req, res) => {
    if (req.url === "/api/search") {
      res.setHeader("content-type", "application/json");
      res.end(
        JSON.stringify({
          items,
          total: items.length,
          semantic: true,
        }),
      );
      return;
    }
    if (req.url === "/api/assets/a1/thumb") {
      if (options.thumbStatus && options.thumbStatus >= 400) {
        res.statusCode = options.thumbStatus;
        res.end();
        return;
      }
      res.setHeader("content-type", "image/webp");
      res.end(Buffer.from([1, 2, 3]));
      return;
    }
    if (req.url === "/api/assets/a2/thumb") {
      res.setHeader("content-type", "image/webp");
      res.end(Buffer.from([4, 5, 6]));
      return;
    }
    res.statusCode = 404;
    res.end();
  });
  await new Promise<void>((resolve) => engine.listen(0, "127.0.0.1", resolve));
  cleanups.push(
    () => new Promise((done) => engine.close(() => done())),
  );

  const address = engine.address();
  const port = typeof address === "object" && address ? address.port : 0;
  const dir = await mkdtemp(path.join(tmpdir(), "assetfinder-mcp-"));
  const runtimeFile = path.join(dir, "engine-runtime.json");
  await writeFile(
    runtimeFile,
    JSON.stringify({ baseUrl: `http://127.0.0.1:${port}`, token: "test-token" }),
  );

  const [clientTransport, serverTransport] = InMemoryTransport.createLinkedPair();
  const server = createServer({ runtimeFile });
  await server.connect(serverTransport);
  cleanups.push(() => server.close());

  const client = new Client({ name: "test-client", version: "1.0.0" });
  await client.connect(clientTransport);
  cleanups.push(() => client.close());
  return client;
}

describe("search_assets", () => {
  it("returns text JSON and image content", async () => {
    const client = await harness();
    const result = await client.callTool({
      name: "search_assets",
      arguments: { query: "方块", types: ["png"] },
    });

    expect(result.isError).toBeFalsy();
    const content = result.content as Array<{ type: string; text?: string }>;
    const text = content[0];
    expect(text.type).toBe("text");
    if (text.type !== "text" || !text.text) {
      throw new Error("expected text");
    }
    expect(JSON.parse(text.text).items[0]).toMatchObject({
      id: "a1",
      kind: "image",
      ext: "png",
      primary_path: "D:/lib/a.png",
      has_thumbnail: true,
    });
    expect(content.some((block) => block.type === "image")).toBe(true);
  });

  it("keeps the text result when one thumbnail fails", async () => {
    const client = await harness({ thumbStatus: 500, extraItem: true });
    const result = await client.callTool({
      name: "search_assets",
      arguments: { query: "方块", limit: 5 },
    });

    expect(result.isError).toBeFalsy();
    const content = result.content as Array<{ type: string; text?: string }>;
    const text = content[0];
    if (text.type !== "text" || !text.text) {
      throw new Error("expected text");
    }
    const payload = JSON.parse(text.text);
    expect(payload.items).toHaveLength(2);
    expect(payload.items[0].has_thumbnail).toBe(false);
    expect(payload.items[1].has_thumbnail).toBe(true);
    expect(content.filter((block) => block.type === "image")).toHaveLength(1);
  });

  it("normalizes png to image and rejects unknown types", () => {
    expect(normalizeKinds(["spine", "png"])).toEqual(["spine", "image"]);
    expect(() => normalizeKinds(["svg"])).toThrow("不支持的素材类型");
  });

  it("returns an actionable error when the app is not running", async () => {
    const [clientTransport, serverTransport] = InMemoryTransport.createLinkedPair();
    const server = createServer({
      runtimeFile: path.join(tmpdir(), "missing-runtime.json"),
    });
    await server.connect(serverTransport);
    cleanups.push(() => server.close());

    const client = new Client({ name: "test-client", version: "1.0.0" });
    await client.connect(clientTransport);
    cleanups.push(() => client.close());

    const result = await client.callTool({
      name: "search_assets",
      arguments: { query: "方块" },
    });
    expect(result.isError).toBe(true);
    expect(JSON.stringify(result.content)).toContain("AssetFinder 未运行");
  });

  it("rejects min_size greater than max_size", async () => {
    const client = await harness();
    const result = await client.callTool({
      name: "search_assets",
      arguments: { query: "方块", min_size: 512, max_size: 64 },
    });
    expect(result.isError).toBe(true);
    expect(JSON.stringify(result.content)).toContain("min_size");
  });
});