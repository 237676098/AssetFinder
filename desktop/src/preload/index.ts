import { contextBridge, ipcRenderer } from "electron";

const engine = ipcRenderer.sendSync("engine:info") as {
  baseUrl: string;
  token: string;
};

contextBridge.exposeInMainWorld("assetfinder", {
  engine,
  platform: process.platform,
  pickFolder: () => ipcRenderer.invoke("dialog:pickFolder"),
  pickImage: () => ipcRenderer.invoke("dialog:pickImage"),
  revealPath: (path: string) => ipcRenderer.invoke("shell:reveal", path),
});