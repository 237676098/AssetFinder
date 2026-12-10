// @vitest-environment node
import { describe, expect, it } from "vitest";

import { buildMcpInfo, toConfigPath } from "./mcpInfo";

describe("buildMcpInfo", () => {
  it("uses forward slashes and quotes Windows paths with spaces", () => {
    const info = buildMcpInfo({
      isPackaged: true,
      appPath: "C:\\Program Files\\AssetFinder\\resources\\app.asar",
      resourcesPath: "C:\\Program Files\\AssetFinder\\resources",
      userData: "C:\\Users\\a b\\AppData\\Roaming\\assetfinder-desktop",
      platform: "win32",
    });

    expect(info.serverPath).toBe(
      "C:/Program Files/AssetFinder/resources/mcp/server.mjs",
    );
    expect(info.nodePath).toBe(
      "C:/Program Files/AssetFinder/resources/node/node.exe",
    );
    expect(info.claudeCodeCommand).toContain(
      'ASSETFINDER_RUNTIME_FILE="C:/Users/a b/AppData/Roaming/assetfinder-desktop/engine-runtime.json"',
    );
    expect(info.claudeCodeCommand).toContain(
      'assetfinder -- "C:/Program Files/AssetFinder/resources/node/node.exe" "C:/Program Files/AssetFinder/resources/mcp/server.mjs"',
    );
    expect(info.codexConfig).not.toContain("\\");
  });

  it("uses the local node and out/mcp in development", () => {
    const info = buildMcpInfo({
      isPackaged: false,
      appPath: "D:/repo/AssetFinder/desktop",
      resourcesPath: "D:/repo/AssetFinder/desktop/resources",
      userData: "C:/Users/a b/AppData/Roaming/assetfinder-desktop",
      platform: "win32",
    });
    expect(info.nodePath).toBe("node");
    expect(info.serverPath).toBe(
      "D:/repo/AssetFinder/desktop/out/mcp/server.mjs",
    );
  });

  it("normalizes backslashes", () => {
    expect(toConfigPath("C:\\a\\b")).toBe("C:/a/b");
  });
});