import path from "node:path";

import { app, BrowserWindow, dialog, Notification } from "electron";
import type { Tray } from "electron";

import { startEngine, type EngineHandle } from "./engine";
import { registerIpc } from "./ipc";
import { removeRuntimeFile, writeRuntimeFile } from "./runtime";
import { canShowWindow, createTray } from "./tray";

let engineHandle: EngineHandle | null = null;
let mainWindow: BrowserWindow | null = null;
let tray: Tray | null = null;
let isQuitting = false;
let engineReady = false;
let closeHintShown = false;

function showCloseHint(): void {
  if (!Notification.isSupported()) {
    return;
  }
  new Notification({
    title: "AssetFinder",
    body: "已最小化到托盘，右键托盘图标可退出。",
  }).show();
}

function showWindow(): void {
  if (!canShowWindow(engineReady)) {
    return;
  }
  if (!mainWindow) {
    createWindow();
    return;
  }
  if (mainWindow.isMinimized()) {
    mainWindow.restore();
  }
  mainWindow.show();
  mainWindow.focus();
}

function createWindow(): void {
  if (mainWindow) {
    return;
  }
  mainWindow = new BrowserWindow({
    width: 1440,
    height: 900,
    minWidth: 1100,
    minHeight: 720,
    backgroundColor: "#141414",
    show: false,
    webPreferences: {
      preload: path.join(__dirname, "../preload/index.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });

  mainWindow.once("ready-to-show", () => mainWindow?.show());
  mainWindow.webContents.setWindowOpenHandler(() => ({ action: "deny" }));

  const devUrl = process.env.ELECTRON_RENDERER_URL;
  if (devUrl) {
    void mainWindow.loadURL(devUrl);
  } else {
    void mainWindow.loadFile(path.join(__dirname, "../renderer/index.html"));
  }

  mainWindow.on("close", (event) => {
    if (isQuitting) {
      return;
    }
    event.preventDefault();
    mainWindow?.hide();
    if (!closeHintShown) {
      closeHintShown = true;
      showCloseHint();
    }
  });

  mainWindow.on("closed", () => {
    mainWindow = null;
  });
}

const gotLock = app.requestSingleInstanceLock();

if (!gotLock) {
  app.quit();
} else {
  app.on("second-instance", () => {
    showWindow();
  });

  app.whenReady().then(async () => {
    try {
      if (process.platform === "win32") {
        app.setAppUserModelId("com.assetfinder.desktop");
      }
      engineHandle = await startEngine();
      await writeRuntimeFile(engineHandle);
      registerIpc(engineHandle);
      engineReady = true;
      createWindow();
      tray = await createTray({
        onShow: showWindow,
        onQuit: () => {
          isQuitting = true;
          app.quit();
        },
      });
    } catch (error) {
      dialog.showErrorBox(
        "AssetFinder 启动失败",
        error instanceof Error ? error.message : String(error),
      );
      app.quit();
    }
  });

  app.on("activate", () => {
    showWindow();
  });

  app.on("window-all-closed", () => {
    // 应用由托盘驻留；真正退出统一走 isQuitting。
  });

  app.on("before-quit", () => {
    isQuitting = true;
    engineHandle?.stop();
    engineHandle = null;
    void removeRuntimeFile();
    tray?.destroy();
    tray = null;
  });
}