import { createInterface } from "node:readline";

import { renderSpine } from "./render.mjs";

const lines = createInterface({
  input: process.stdin,
  terminal: false,
});

lines.on("line", async (line) => {
  if (!line.trim()) {
    return;
  }
  let request;
  try {
    request = JSON.parse(line);
    const result = await renderSpine(request);
    process.stdout.write(
      `${JSON.stringify({ id: request.id, result })}\n`,
    );
  } catch (error) {
    process.stdout.write(
      `${JSON.stringify({
        id: request?.id ?? null,
        error: error instanceof Error ? error.message : String(error),
      })}\n`,
    );
  }
});