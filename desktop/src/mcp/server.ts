import path from "node:path";
import { pathToFileURL } from "node:url";

import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import type { CallToolResult } from "@modelcontextprotocol/sdk/types.js";
import { z } from "zod";

import { requestSearch, requestThumbnail } from "./engineClient";
import {
  readRuntimeInfo,
  resolveRuntimeInfo,
  type RuntimeInfo,
} from "./runtime";

const SERVER_VERSION = "0.1.0";

const KIND_ALIASES: Record<string, string> = {
  image: "image",
  png: "image",
  jpg: "image",
  jpeg: "image",
  webp: "image",
  apng: "apng",
  spine: "spine",
};

export function normalizeKinds(types?: string[]): string[] | undefined {
  const kinds: string[] = [];
  for (const value of types ?? []) {
    const kind = KIND_ALIASES[value.toLowerCase()];
    if (!kind) {
      throw new Error(`不支持的素材类型：${value}`);
    }
    if (!kinds.includes(kind)) {
      kinds.push(kind);
    }
  }
  return kinds.length > 0 ? kinds : undefined;
}

function toolError(message: string): CallToolResult {
  return {
    isError: true,
    content: [{ type: "text", text: message }],
  };
}

async function runtimeFor(runtimeFile?: string): Promise<RuntimeInfo> {
  return runtimeFile ? readRuntimeInfo(runtimeFile) : resolveRuntimeInfo();
}

export function createServer(options: { runtimeFile?: string } = {}): McpServer {
  const server = new McpServer({
    name: "assetfinder",
    version: SERVER_VERSION,
  });

  server.registerTool(
    "search_assets",
    {
      title: "检索素材",
      description:
        "按提示词批量检索本地素材，返回类型、路径与缩略图。仅 AssetFinder 运行期间可用；只读。",
      inputSchema: {
        query: z
          .string()
          .describe("自然语言提示词，例如“木质宝箱”“红色按钮”"),
        types: z
          .array(z.string())
          .optional()
          .describe(
            "素材类型过滤：image / apng / spine；png/jpg/jpeg/webp 等价于 image。不传返回所有类型。",
          ),
        min_size: z
          .number()
          .int()
          .min(0)
          .optional()
          .describe("素材长边最小值（像素，含）"),
        max_size: z
          .number()
          .int()
          .min(0)
          .optional()
          .describe("素材长边最大值（像素，含）"),
        limit: z
          .number()
          .int()
          .min(1)
          .max(20)
          .default(12)
          .describe("返回数量，默认 12，最大 20"),
      },
    },
    async ({ query, types, min_size, max_size, limit }) => {
      if (
        min_size !== undefined &&
        max_size !== undefined &&
        min_size > max_size
      ) {
        return toolError("min_size 不能大于 max_size");
      }

      let kinds: string[] | undefined;
      try {
        kinds = normalizeKinds(types);
      } catch (error) {
        return toolError(error instanceof Error ? error.message : String(error));
      }

      let runtime: RuntimeInfo;
      try {
        runtime = await runtimeFor(options.runtimeFile);
      } catch {
        return toolError("AssetFinder 未运行，请先打开应用");
      }

      try {
        const page = await requestSearch(runtime, {
          query,
          filters: {
            kinds,
            min_size,
            max_size,
            workspace_id: null,
            only_ready: false,
          },
          limit,
          offset: 0,
        });

        const items = page.items.map((card) => ({
          id: card.id,
          kind: card.kind,
          ext: path.extname(card.primary_path).slice(1).toLowerCase(),
          display_name: card.display_name,
          primary_path: card.primary_path,
          width: card.width,
          height: card.height,
          caption: card.caption,
          score: card.score,
          has_thumbnail: Boolean(card.thumb_url),
        }));

        const thumbnailResults = await Promise.allSettled(
          page.items.map(async (card) =>
            card.thumb_url ? requestThumbnail(runtime, card.id) : null,
          ),
        );
        const thumbnails = thumbnailResults.map((result) =>
          result.status === "fulfilled" ? result.value : null,
        );

        thumbnails.forEach((thumbnail, index) => {
          if (!thumbnail) {
            items[index].has_thumbnail = false;
          }
        });

        const content: CallToolResult["content"] = [
          {
            type: "text",
            text: JSON.stringify({
              query,
              types: kinds,
              total: page.total,
              items,
            }),
          },
        ];

        thumbnails.forEach((thumbnail, index) => {
          if (!thumbnail) {
            return;
          }
          content.push({
            type: "text",
            text: `[thumbnail] asset_id=${items[index].id} name=${items[index].display_name}`,
          });
          content.push({
            type: "image",
            data: thumbnail.data,
            mimeType: thumbnail.mimeType,
          });
        });

        return { content };
      } catch (error) {
        return toolError(error instanceof Error ? error.message : String(error));
      }
    },
  );

  return server;
}

export async function main(): Promise<void> {
  const server = createServer();
  await server.connect(new StdioServerTransport());
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  void main();
}
