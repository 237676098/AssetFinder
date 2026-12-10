// @vitest-environment node
import { mkdtemp, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { describe, expect, it } from "vitest";

import { candidateRuntimeFiles, readRuntimeInfo } from "./runtime";

describe("MCP runtime discovery", () => {
  it("prefers ASSETFINDER_RUNTIME_FILE", () => {
    const files = candidateRuntimeFiles(
      { ASSETFINDER_RUNTIME_FILE: "C:/custom/runtime.json" } as NodeJS.ProcessEnv,
      "win32",
      "C:/Users/tester",
    );
    expect(files[0]).toBe("C:/custom/runtime.json");
  });

  it("falls back to both userData directory names", () => {
    const files = candidateRuntimeFiles(
      {} as NodeJS.ProcessEnv,
      "win32",
      "C:/Users/tester",
    );
    expect(files).toHaveLength(2);
    expect(files[0]).toContain("assetfinder-desktop");
    expect(files[1]).toContain("AssetFinder");
  });

  it("reads a valid runtime file", async () => {
    const dir = await mkdtemp(path.join(tmpdir(), "assetfinder-mcp-"));
    const file = path.join(dir, "engine-runtime.json");
    await writeFile(
      file,
      JSON.stringify({ baseUrl: "http://127.0.0.1:1", token: "t" }),
    );
    await expect(readRuntimeInfo(file)).resolves.toMatchObject({
      baseUrl: "http://127.0.0.1:1",
      token: "t",
    });
  });
});