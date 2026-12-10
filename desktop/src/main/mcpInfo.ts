import path from "node:path";

import type { McpInfo } from "../shared/types";

export interface McpInfoInput {
  isPackaged: boolean;
  appPath: string;
  resourcesPath: string;
  userData: string;
  platform: NodeJS.Platform;
}

export function toConfigPath(value: string): string {
  return value.replaceAll("\\", "/");
}

export function buildMcpInfo(input: McpInfoInput): McpInfo {
  const nodePath = input.isPackaged
    ? toConfigPath(
        path.join(
          input.resourcesPath,
          "node",
          input.platform === "win32" ? "node.exe" : "node",
        ),
      )
    : "node";
  const serverPath = input.isPackaged
    ? toConfigPath(path.join(input.resourcesPath, "mcp", "server.mjs"))
    : toConfigPath(path.join(input.appPath, "out", "mcp", "server.mjs"));
  const runtimeFile = toConfigPath(
    path.join(input.userData, "engine-runtime.json"),
  );

  return {
    nodePath,
    serverPath,
    runtimeFile,
    claudeCodeCommand:
      `claude mcp add --transport stdio --scope user ` +
      `-e ASSETFINDER_RUNTIME_FILE="${runtimeFile}" ` +
      `assetfinder -- "${nodePath}" "${serverPath}"`,
    codexConfig:
      `[mcp_servers.assetfinder]\n` +
      `command = "${nodePath}"\n` +
      `args = ["${serverPath}"]\n` +
      `env = { ASSETFINDER_RUNTIME_FILE = "${runtimeFile}" }`,
  };
}
