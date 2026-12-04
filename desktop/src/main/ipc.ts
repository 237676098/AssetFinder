import { readFile } from "node:fs/promises";
import path from "node:path";

import { dialog, ipcMain, shell } from "electron";

import type { EngineHandle } from "./engine";

const IMAGE_EXTENSIONS = ["png", "jpg", "jpeg", "webp", "apng"];

export function registerIpc(handle: EngineHandle): void {
  ipcMain.on("engine:info", (event) => {
    event.returnValue = { baseUrl: handle.baseUrl, token: handle.token };
  });

  ipcMain.handle("dialog:pickFolder", async () => {
    const result = await dialog.showOpenDialog({ properties: ["openDirectory"] });
    return result.canceled ? null : result.filePaths[0];
  });

  ipcMain.handle("dialog:pickImage", async () => {
    const result = await dialog.showOpenDialog({
      properties: ["openFile"],
      filters: [{ name: "Images", extensions: IMAGE_EXTENSIONS }],
    });
    if (result.canceled) {
      return null;
    }
    const filePath = result.filePaths[0];
    const data = await readFile(filePath);
    return {
      name: path.basename(filePath),
      data: data.buffer.slice(data.byteOffset, data.byteOffset + data.byteLength) as ArrayBuffer,
    };
  });

  ipcMain.handle("shell:reveal", (_event, filePath: string) => {
    shell.showItemInFolder(filePath);
  });
}