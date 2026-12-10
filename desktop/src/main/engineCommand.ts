export function engineCommand(engineDir: string): { command: string; args: string[] } {
  return {
    command: "uv",
    args: ["run", "--project", engineDir, "python", "-m", "assetfinder"],
  };
}

export function killCommand(
  platform: NodeJS.Platform,
  pid: number,
): { command: string; args: string[] } | null {
  if (platform === "win32") {
    return { command: "taskkill", args: ["/pid", String(pid), "/T", "/F"] };
  }
  return null;
}