import { expect, it } from "vitest";

import { engineCommand } from "./engineCommand";

it("builds dev engine command", () => {
  expect(engineCommand("C:/repo/engine")).toEqual({
    command: "uv",
    args: ["run", "--project", "C:/repo/engine", "python", "-m", "assetfinder"],
  });
});