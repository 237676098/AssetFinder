import { readFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";

export interface RuntimeInfo {
  baseUrl: string;
  token: string;
  pid?: number;
  version?: string;
  startedAt?: string;
}

export function candidateRuntimeFiles(
  env: NodeJS.ProcessEnv,
  platform: NodeJS.Platform,
  homeDir: string,
): string[] {
  const override = env.ASSETFINDER_RUNTIME_FILE;
  if (override) {
    return [override];
  }

  let appData: string;
  if (platform === "win32") {
    appData = env.APPDATA ?? path.join(homeDir, "AppData", "Roaming");
  } else if (platform === "darwin") {
    appData = path.join(homeDir, "Library", "Application Support");
  } else {
    appData = env.XDG_CONFIG_HOME ?? path.join(homeDir, ".config");
  }

  return [
    path.join(appData, "assetfinder-desktop", "engine-runtime.json"),
    path.join(appData, "AssetFinder", "engine-runtime.json"),
  ];
}

export async function readRuntimeInfo(filePath: string): Promise<RuntimeInfo> {
  const raw = JSON.parse(await readFile(filePath, "utf8")) as Partial<RuntimeInfo>;
  if (
    typeof raw.baseUrl !== "string" ||
    raw.baseUrl.length === 0 ||
    typeof raw.token !== "string" ||
    raw.token.length === 0
  ) {
    throw new Error("运行时文件无效");
  }
  return raw as RuntimeInfo;
}

export async function resolveRuntimeInfo(): Promise<RuntimeInfo> {
  for (const file of candidateRuntimeFiles(
    process.env,
    process.platform,
    os.homedir(),
  )) {
    try {
      return await readRuntimeInfo(file);
    } catch {
      // 尝试下一个候选路径
    }
  }
  throw new Error("AssetFinder 未运行，请先打开应用");
}
