export function engineCommand(engineDir: string): { command: string; args: string[] } {
  return {
    command: "uv",
    args: ["run", "--project", engineDir, "python", "-m", "assetfinder"],
  };
}