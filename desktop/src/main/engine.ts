import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import crypto from "node:crypto";
import net from "node:net";
import path from "node:path";

import { app } from "electron";

import { engineCommand, killCommand } from "./engineCommand";

export interface EngineHandle {
  baseUrl: string;
  token: string;
  stop: () => void;
}

function freePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.unref();
    server.on("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const address = server.address();
      const port = typeof address === "object" && address !== null ? address.port : 0;
      server.close(() => resolve(port));
    });
  });
}

function engineDir(): string {
  return (
    process.env.ASSETFINDER_ENGINE_DIR ??
    path.resolve(app.getAppPath(), "..", "engine")
  );
}

async function waitForSession(
  baseUrl: string,
  token: string,
  child: ChildProcess,
  stderr: () => string,
): Promise<void> {
  const deadline = Date.now() + 20_000;
  while (Date.now() < deadline) {
    if (child.exitCode !== null) {
      throw new Error(`引擎进程已退出（code ${child.exitCode}）：${stderr()}`);
    }
    try {
      const response = await fetch(
        `${baseUrl}/api/session?token=${encodeURIComponent(token)}`,
      );
      if (response.ok) {
        return;
      }
    } catch {
      // engine not listening yet
    }
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error(`引擎启动超时：${stderr()}`);
}

function packagedEnginePath(): string {
  const name = process.platform === "win32" ? "assetfinder-engine.exe" : "assetfinder-engine";
  return path.join(process.resourcesPath, "engine", name);
}

function resolveEngine(): { command: string; args: string[]; cwd: string } {
  const override = process.env.ASSETFINDER_ENGINE_EXE;
  if (override) {
    return { command: override, args: [], cwd: path.dirname(override) };
  }
  if (app.isPackaged) {
    const command = packagedEnginePath();
    return { command, args: [], cwd: path.dirname(command) };
  }
  const directory = engineDir();
  return { ...engineCommand(directory), cwd: path.dirname(directory) };
}

export async function startEngine(): Promise<EngineHandle> {
  const port = await freePort();
  const token = crypto.randomBytes(32).toString("hex");
  const { command, args, cwd } = resolveEngine();
  const baseUrl = `http://127.0.0.1:${port}`;

  const env: NodeJS.ProcessEnv = {
    ...process.env,
    ASSETFINDER_DATA_DIR: process.env.ASSETFINDER_DATA_DIR ?? app.getPath("userData"),
    ASSETFINDER_PORT: String(port),
    ASSETFINDER_TOKEN: token,
    PYTHONUNBUFFERED: "1",
  };
  if (app.isPackaged) {
    env.ASSETFINDER_SPINE_RENDER_SERVICE ??= path.join(
      process.resourcesPath,
      "spine-render",
    );
    env.ASSETFINDER_VLM_RUNTIME_DIR ??= path.join(process.resourcesPath, "vlm");
    env.PATH = `${path.join(process.resourcesPath, "node")}${path.delimiter}${process.env.PATH ?? ""}`;
  }

  const child = spawn(command, args, {
    cwd,
    env,
    stdio: ["ignore", "pipe", "pipe"],
    windowsHide: true,
  });

  let stderrTail = "";
  child.stderr?.on("data", (chunk: Buffer) => {
    const text = chunk.toString();
    stderrTail = (stderrTail + text).slice(-4000);
    process.stderr.write(`[engine] ${text}`);
  });
  child.stdout?.on("data", (chunk: Buffer) => {
    process.stdout.write(`[engine] ${chunk.toString()}`);
  });

  try {
    await waitForSession(baseUrl, token, child, () => stderrTail);
  } catch (error) {
    child.kill();
    throw error;
  }

  return {
    baseUrl,
    token,
    stop: () => {
      if (child.exitCode !== null) {
        return;
      }
      const command = child.pid ? killCommand(process.platform, child.pid) : null;
      if (command) {
        spawnSync(command.command, command.args, {
          windowsHide: true,
          stdio: "ignore",
        });
        return;
      }
      child.kill();
    },
  };
}