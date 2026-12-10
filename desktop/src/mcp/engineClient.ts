import type { RuntimeInfo } from "./runtime";

export interface SearchCard {
  id: string;
  kind: string;
  display_name: string;
  primary_path: string;
  width: number | null;
  height: number | null;
  caption: string;
  score: number | null;
  thumb_url: string | null;
}

export interface SearchResponse {
  items: SearchCard[];
  total: number;
  semantic: boolean;
}

export interface SearchRequestBody {
  query: string;
  filters: {
    kinds?: string[];
    min_size?: number;
    max_size?: number;
    workspace_id: null;
    only_ready: false;
  };
  limit: number;
  offset: number;
}

export interface Thumbnail {
  data: string;
  mimeType: string;
}

export class EngineRequestError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = "EngineRequestError";
  }
}

async function request(
  runtime: RuntimeInfo,
  path: string,
  init?: RequestInit,
): Promise<Response> {
  try {
    const response = await fetch(`${runtime.baseUrl}${path}`, {
      ...init,
      headers: {
        "X-AssetFinder-Token": runtime.token,
        ...init?.headers,
      },
      signal: AbortSignal.timeout(30_000),
    });
    if (response.ok) {
      return response;
    }

    let message = `引擎请求失败（${response.status}）`;
    try {
      const body = (await response.json()) as {
        detail?: { code?: string; message?: string };
      };
      if (body.detail?.message) {
        message = body.detail.message;
      }
    } catch {
      // 保留默认错误信息
    }
    throw new EngineRequestError(message, response.status);
  } catch (error) {
    if (error instanceof EngineRequestError) {
      throw error;
    }
    if (error instanceof Error && error.name === "AbortError") {
      throw new Error("引擎响应超时");
    }
    const cause = (error as { cause?: { code?: string } })?.cause;
    if (cause?.code === "ECONNREFUSED" || /fetch failed/i.test(String(error))) {
      throw new Error("AssetFinder 未运行，请先打开应用");
    }
    throw error;
  }
}

export async function requestSearch(
  runtime: RuntimeInfo,
  body: SearchRequestBody,
): Promise<SearchResponse> {
  const response = await request(runtime, "/api/search", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
  return (await response.json()) as SearchResponse;
}

export async function requestThumbnail(
  runtime: RuntimeInfo,
  assetId: string,
): Promise<Thumbnail | null> {
  try {
    const response = await request(
      runtime,
      `/api/assets/${encodeURIComponent(assetId)}/thumb`,
    );
    return {
      data: Buffer.from(await response.arrayBuffer()).toString("base64"),
      mimeType: response.headers.get("content-type") ?? "image/webp",
    };
  } catch (error) {
    if (error instanceof EngineRequestError && error.status === 404) {
      return null;
    }
    throw error;
  }
}
