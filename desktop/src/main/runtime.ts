import { mkdir, rename, rm, writeFile } from "node:fs/promises";
import path from "node:path";

import type { EngineHandle } from "./engine";

export interface RuntimeInfo {
  baseUrl: string;
  token: string;
  pid: number;
  version: string;
  startedAt: string;
}

export function runtimeFileAt(userDataDir: string): string {
  return path.join(userDataDir, "engine-runtime.json");
}

export async function writeRuntimeFileAt(
  filePath: string,
  info: RuntimeInfo,
): Promise<void> {
  await mkdir(path.dirname(filePath), { recursive: true });
  const temp = `${filePath}.tmp`;
  await writeFile(temp, JSON.stringify(info, null, 2), { mode: 0o600 });
  await rename(temp, filePath);
}

export async function removeRuntimeFileAt(filePath: string): Promise<void> {
  await rm(filePath, { force: true });
}

export async function writeRuntimeFile(
  handle: Pick<EngineHandle, "baseUrl" | "token">,
): Promise<void> {
  const { app } = await import("electron");
  await writeRuntimeFileAt(runtimeFileAt(app.getPath("userData")), {
    baseUrl: handle.baseUrl,
    token: handle.token,
    pid: process.pid,
    version: app.getVersion(),
    startedAt: new Date().toISOString(),
  });
}

export async function removeRuntimeFile(): Promise<void> {
  const { app } = await import("electron");
  await removeRuntimeFileAt(runtimeFileAt(app.getPath("userData")));
}
