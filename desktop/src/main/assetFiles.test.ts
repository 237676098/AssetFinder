import { mkdtemp, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { afterEach, describe, expect, it, vi } from "vitest";

import { assetFilePaths } from "./assetFiles";

const engine = { baseUrl: "http://127.0.0.1:1", token: "token" };

describe("assetFilePaths", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("collects existing primary and related files once", async () => {
    const dir = await mkdtemp(join(tmpdir(), "af-asset-files-"));
    const primary = join(dir, "hero.json");
    const atlas = join(dir, "hero.atlas");
    await writeFile(primary, "{}");
    await writeFile(atlas, "atlas");
    const fetchMock = vi.fn(async () => ({
      ok: true,
      json: async () => ({
        primary_path: primary,
        related_paths: [atlas, primary, join(dir, "missing.png")],
      }),
    }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(assetFilePaths(engine, "asset id")).resolves.toEqual([
      primary,
      atlas,
    ]);
    expect(fetchMock).toHaveBeenCalledWith(
      "http://127.0.0.1:1/api/assets/asset%20id",
      { headers: { "X-AssetFinder-Token": "token" } },
    );
  });

  it("rejects when no original file exists", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({
        ok: true,
        json: async () => ({
          primary_path: "/missing/a.png",
          related_paths: [],
        }),
      })),
    );

    await expect(assetFilePaths(engine, "a")).rejects.toThrow(
      "原始资源文件不存在",
    );
  });

  it("rejects when the asset request fails", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => ({ ok: false })));

    await expect(assetFilePaths(engine, "a")).rejects.toThrow(
      "无法读取素材信息",
    );
  });
});
