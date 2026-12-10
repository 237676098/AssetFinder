// @vitest-environment node
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterEach, describe, expect, it } from "vitest";

import {
  removeRuntimeFileAt,
  runtimeFileAt,
  writeRuntimeFileAt,
} from "./runtime";

const dirs: string[] = [];

async function tempDir(): Promise<string> {
  const dir = await mkdtemp(path.join(tmpdir(), "assetfinder-runtime-"));
  dirs.push(dir);
  return dir;
}

afterEach(async () => {
  await Promise.all(
    dirs.splice(0).map((dir) => rm(dir, { recursive: true, force: true })),
  );
});

describe("runtime discovery file", () => {
  it("writes atomically and removes the file", async () => {
    const dir = await tempDir();
    const file = runtimeFileAt(dir);

    await writeRuntimeFileAt(file, {
      baseUrl: "http://127.0.0.1:54321",
      token: "abc",
      pid: 123,
      version: "0.1.0",
      startedAt: "2026-12-11T00:00:00.000Z",
    });

    expect(JSON.parse(await readFile(file, "utf8"))).toMatchObject({
      baseUrl: "http://127.0.0.1:54321",
      token: "abc",
    });

    await removeRuntimeFileAt(file);
    await expect(readFile(file, "utf8")).rejects.toThrow();
  });

  it("ignores a missing file on removal", async () => {
    const dir = await tempDir();
    await expect(
      removeRuntimeFileAt(runtimeFileAt(dir)),
    ).resolves.toBeUndefined();
  });
});