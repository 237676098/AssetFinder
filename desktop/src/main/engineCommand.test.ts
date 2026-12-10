import { expect, it } from "vitest";

import { engineCommand, killCommand } from "./engineCommand";

it("builds dev engine command", () => {
  expect(engineCommand("C:/repo/engine")).toEqual({
    command: "uv",
    args: ["run", "--project", "C:/repo/engine", "python", "-m", "assetfinder"],
  });
});

it("kills the whole process tree on Windows", () => {
  expect(killCommand("win32", 123)).toEqual({
    command: "taskkill",
    args: ["/pid", "123", "/T", "/F"],
  });
});

it("uses the default child kill on other platforms", () => {
  expect(killCommand("darwin", 123)).toBeNull();
  expect(killCommand("linux", 123)).toBeNull();
});