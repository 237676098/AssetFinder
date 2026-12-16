import { app, dialog, ipcMain, shell } from "electron";

import { copyAssetFiles } from "./clipboardFiles";
import type { EngineHandle } from "./engine";
import { buildMcpInfo } from "./mcpInfo";

export function registerIpc(handle: EngineHandle): void {
  ipcMain.on("engine:info", (event) => {
    event.returnValue = { baseUrl: handle.baseUrl, token: handle.token };
  });

  ipcMain.handle("dialog:pickFolder", async () => {
    const result = await dialog.showOpenDialog({ properties: ["openDirectory"] });
    return result.canceled ? null : result.filePaths[0];
  });

  ipcMain.handle("shell:reveal", (_event, filePath: string) => {
    shell.showItemInFolder(filePath);
  });

  ipcMain.handle("clipboard:copyFiles", (_event, assetId: string) => {
    if (typeof assetId !== "string" || !assetId) {
      throw new Error("素材 id 无效");
    }
    return copyAssetFiles(handle, assetId);
  });

  ipcMain.handle("mcp:info", () =>
    buildMcpInfo({
      isPackaged: app.isPackaged,
      appPath: app.getAppPath(),
      resourcesPath: process.resourcesPath,
      userData: app.getPath("userData"),
      platform: process.platform,
    }),
  );
}