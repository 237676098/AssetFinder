import { execFile } from "node:child_process";

import { clipboard } from "electron";

import type { EngineHandle } from "./engine";
import { assetFilePaths } from "./assetFiles";

const POWERSHELL_SCRIPT =
  "$files = ConvertFrom-Json $env:ASSETFINDER_CLIPBOARD_FILES; " +
  "Add-Type -AssemblyName System.Windows.Forms; " +
  "$list = New-Object System.Collections.Specialized.StringCollection; " +
  "foreach ($file in $files) { [void]$list.Add([string]$file) }; " +
  "[System.Windows.Forms.Clipboard]::SetFileDropList($list)";

/** 把文件列表写入 Windows 剪贴板（CF_HDROP），可直接粘贴到资源管理器/聊天工具。 */
function copyFilesWindows(paths: string[]): Promise<void> {
  return new Promise((resolve, reject) => {
    execFile(
      "powershell.exe",
      ["-NoProfile", "-STA", "-Command", POWERSHELL_SCRIPT],
      {
        env: {
          ...process.env,
          ASSETFINDER_CLIPBOARD_FILES: JSON.stringify(paths),
        },
        windowsHide: true,
      },
      (error) => {
        if (error) {
          reject(new Error("写入系统剪贴板失败"));
        } else {
          resolve();
        }
      },
    );
  });
}

/** 复制素材的原始文件，返回复制的文件数。 */
export async function copyAssetFiles(
  handle: EngineHandle,
  assetId: string,
): Promise<number> {
  const paths = await assetFilePaths(handle, assetId);
  if (process.platform === "win32") {
    await copyFilesWindows(paths);
  } else {
    await clipboard.writeText(paths.join("\n"));
  }
  return paths.length;
}
