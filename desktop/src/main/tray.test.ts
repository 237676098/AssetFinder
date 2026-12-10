// @vitest-environment node
import path from "node:path";
import { describe, expect, it } from "vitest";

import { canShowWindow, trayIconPath } from "./tray";

describe("canShowWindow", () => {
  it("waits for the engine and IPC before creating a window", () => {
    expect(canShowWindow(false)).toBe(false);
    expect(canShowWindow(true)).toBe(true);
  });
});

describe("trayIconPath", () => {
  it("uses resources/tray.png in development", () => {
    const result = trayIconPath({
      isPackaged: false,
      appPath: "D:/repo/AssetFinder/desktop",
      resourcesPath: "D:/repo/AssetFinder/desktop/resources",
      platform: "win32",
    });
    expect(result).toBe(
      path.join("D:/repo/AssetFinder/desktop", "resources", "tray.png"),
    );
  });

  it("uses the packaged resource path", () => {
    const result = trayIconPath({
      isPackaged: true,
      appPath: "C:/Program Files/AssetFinder/resources/app.asar",
      resourcesPath: "C:/Program Files/AssetFinder/resources",
      platform: "win32",
    });
    expect(result).toBe(
      path.join("C:/Program Files/AssetFinder/resources", "tray.png"),
    );
  });

  it("uses the template icon on macOS", () => {
    const result = trayIconPath({
      isPackaged: true,
      appPath: "/Applications/AssetFinder.app/Contents/Resources/app.asar",
      resourcesPath: "/Applications/AssetFinder.app/Contents/Resources",
      platform: "darwin",
    });
    expect(result.endsWith("trayTemplate.png")).toBe(true);
  });
});