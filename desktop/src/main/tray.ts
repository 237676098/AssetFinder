import path from "node:path";

import type { Tray } from "electron";

export interface TrayIconInput {
  isPackaged: boolean;
  appPath: string;
  resourcesPath: string;
  platform: NodeJS.Platform;
}

export function canShowWindow(engineReady: boolean): boolean {
  return engineReady;
}

export function trayIconPath(input: TrayIconInput): string {
  const filename = input.platform === "darwin" ? "trayTemplate.png" : "tray.png";
  return input.isPackaged
    ? path.join(input.resourcesPath, filename)
    : path.join(input.appPath, "resources", filename);
}

export async function createTray(handlers: {
  onShow: () => void;
  onQuit: () => void;
}): Promise<Tray> {
  const { app, Menu, nativeImage, Tray } = await import("electron");
  const icon = nativeImage.createFromPath(
    trayIconPath({
      isPackaged: app.isPackaged,
      appPath: app.getAppPath(),
      resourcesPath: process.resourcesPath,
      platform: process.platform,
    }),
  );
  if (process.platform === "darwin") {
    icon.setTemplateImage(true);
  }

  const tray = new Tray(icon);
  tray.setToolTip("AssetFinder");
  tray.setContextMenu(
    Menu.buildFromTemplate([
      { label: "显示主窗口", click: handlers.onShow },
      { type: "separator" },
      { label: "退出", click: handlers.onQuit },
    ]),
  );
  tray.on("click", handlers.onShow);
  return tray;
}