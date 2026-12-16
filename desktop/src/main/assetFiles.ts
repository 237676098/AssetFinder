import { existsSync } from "node:fs";

import type { EngineHandle } from "./engine";

type EngineInfo = Pick<EngineHandle, "baseUrl" | "token">;

interface AssetPaths {
  primary_path?: unknown;
  related_paths?: unknown;
}

/** 取素材的原始文件列表：主文件 + Spine 的 atlas/贴图等相关文件。 */
export async function assetFilePaths(
  engine: EngineInfo,
  assetId: string,
): Promise<string[]> {
  const response = await fetch(
    `${engine.baseUrl}/api/assets/${encodeURIComponent(assetId)}`,
    { headers: { "X-AssetFinder-Token": engine.token } },
  );
  if (!response.ok) {
    throw new Error("无法读取素材信息");
  }
  const detail = (await response.json()) as AssetPaths;
  const related = Array.isArray(detail.related_paths) ? detail.related_paths : [];
  const candidates = [detail.primary_path, ...related].filter(
    (value): value is string => typeof value === "string" && value.length > 0,
  );
  const existing = [...new Set(candidates)].filter((path) => existsSync(path));
  if (existing.length === 0) {
    throw new Error("原始资源文件不存在");
  }
  return existing;
}
