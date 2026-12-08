import assert from "node:assert/strict";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { createCanvas, loadImage } from "@napi-rs/canvas";

import { renderSpine } from "../render.mjs";

const root = fileURLToPath(new URL("./tmp/", import.meta.url));
await mkdir(root, { recursive: true });

const image = createCanvas(32, 32);
const context = image.getContext("2d");
context.fillStyle = "#d94f70";
context.fillRect(0, 0, 32, 32);
await writeFile(join(root, "mini.png"), image.toBuffer("image/png"));

const atlas = `
mini.png
size: 32,32
format: RGBA8888
filter: Linear,Linear
repeat: none
body
  rotate: false
  xy: 0, 0
  size: 32, 32
  orig: 32, 32
  offset: 0, 0
  index: -1
`;
await writeFile(join(root, "mini.atlas"), atlas);

const skeleton = {
  skeleton: { spine: "3.8.99", width: 64, height: 64 },
  bones: [{ name: "root" }],
  slots: [{ name: "body", bone: "root", attachment: "body" }],
  skins: [
    {
      name: "default",
      attachments: {
        body: { body: { x: 0, y: 0, width: 32, height: 32 } },
      },
    },
  ],
  animations: { idle: { duration: 1 } },
};
await writeFile(
  join(root, "mini.json"),
  JSON.stringify(skeleton),
);

const outPath = join(root, "mini-render.png");
const result = await renderSpine({
  jsonPath: join(root, "mini.json"),
  atlasPath: join(root, "mini.atlas"),
  outPath,
});
assert.ok(result.alpha > 0);
assert.ok(["idle", null].includes(result.animation));

const rendered = await loadImage(await readFile(outPath));
const canvas = createCanvas(rendered.width, rendered.height);
const ctx = canvas.getContext("2d");
ctx.drawImage(rendered, 0, 0);
const pixels = ctx.getImageData(0, 0, rendered.width, rendered.height).data;
let opaque = 0;
for (let index = 3; index < pixels.length; index += 4) {
  if (pixels[index] > 0) {
    opaque++;
  }
}
assert.ok(opaque > 100, `expected rendered pixels, got ${opaque}`);
console.log(JSON.stringify({ ok: true, opaque, result }));