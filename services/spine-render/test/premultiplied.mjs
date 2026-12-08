import assert from "node:assert/strict";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { createCanvas, loadImage } from "@napi-rs/canvas";

import { renderSpine } from "../render.mjs";

const root = fileURLToPath(new URL("./tmp/", import.meta.url));
await mkdir(root, { recursive: true });

const page = createCanvas(32, 32);
const context = page.getContext("2d");
const pixels = context.createImageData(32, 32);
for (let index = 0; index < pixels.data.length; index += 4) {
  pixels.data[index] = 120;
  pixels.data[index + 1] = 60;
  pixels.data[index + 2] = 40;
  pixels.data[index + 3] = 128;
}
context.putImageData(pixels, 0, 0);
await writeFile(join(root, "pma.png"), page.toBuffer("image/png"));
await writeFile(
  join(root, "pma.atlas"),
  "\npma.png\nsize: 32,32\nformat: RGBA8888\nfilter: Linear,Linear\nrepeat: none\npma: true\nbody\n  rotate: false\n  xy: 0, 0\n  size: 32, 32\n  orig: 32, 32\n  offset: 0, 0\n  index: -1\n",
);
await writeFile(
  join(root, "pma.json"),
  JSON.stringify({
    skeleton: { spine: "3.8.99", width: 32, height: 32 },
    bones: [{ name: "root" }],
    slots: [{ name: "body", bone: "root", attachment: "body" }],
    skins: [
      {
        name: "default",
        attachments: { body: { body: { x: 0, y: 0, width: 32, height: 32 } } },
      },
    ],
    animations: { idle: { duration: 1 } },
  }),
);

const outPath = join(root, "pma-render.png");
await renderSpine({
  jsonPath: join(root, "pma.json"),
  atlasPath: join(root, "pma.atlas"),
  outPath,
  premultipliedAlpha: true,
});

const rendered = await loadImage(await readFile(outPath));
const canvas = createCanvas(rendered.width, rendered.height);
const ctx = canvas.getContext("2d");
ctx.drawImage(rendered, 0, 0);
const [red, green, blue, alpha] = ctx.getImageData(
  rendered.width / 2,
  rendered.height / 2,
  1,
  1,
).data;
assert.ok(red > 220, `expected straightened red, got ${red}`);
assert.ok(green > 100 && green < 140, `unexpected green ${green}`);
assert.ok(blue > 65 && blue < 95, `unexpected blue ${blue}`);
assert.equal(alpha, 128);
console.log(JSON.stringify({ ok: true, red, green, blue, alpha }));