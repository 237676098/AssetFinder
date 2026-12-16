import { contextBridge, ipcRenderer } from "electron";

const engine = ipcRenderer.sendSync("engine:info") as {
  baseUrl: string;
  token: string;
};

contextBridge.exposeInMainWorld("assetfinder", {
  engine,
  platform: process.platform,
  pickFolder: () => ipcRenderer.invoke("dialog:pickFolder"),
  revealPath: (path: string) => ipcRenderer.invoke("shell:reveal", path),
  copyAssetFiles: (assetId: string) =>
    ipcRenderer.invoke("clipboard:copyFiles", assetId),
  mcpInfo: () => ipcRenderer.invoke("mcp:info"),
});