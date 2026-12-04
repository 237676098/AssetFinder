import { readFile, writeFile, mkdir } from "node:fs/promises";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { createCanvas, loadImage } from "@napi-rs/canvas";

const RUNTIME_PATH = new URL("./vendor/spine-canvas-3.8.js", import.meta.url);
const runtimeSource = await readFile(RUNTIME_PATH, "utf8");
const spine = new Function(`${runtimeSource}\n; return spine;`)();

function pageNames(atlasText) {
  const lines = atlasText.split(/\r?\n/);
  const names = [];
  for (let index = 0; index < lines.length; index++) {
    const line = lines[index].trim();
    if (!line || line.startsWith(" ") || line.includes(":")) {
      continue;
    }
    let next = index + 1;
    while (next < lines.length && !lines[next].trim()) {
      next++;
    }
    if (next < lines.length && lines[next].trim().startsWith("size:")) {
      names.push(line);
    }
  }
  return names;
}

function preferredAnimation(animationNames) {
  const preferred = ["idle", "run", "walk", "default", "open"];
  return (
    preferred.find((name) => animationNames.includes(name)) ??
    animationNames[0] ??
    null
  );
}

export async function renderSpine({
  jsonPath,
  atlasPath,
  outPath,
  size = 512,
  animation = null,
  time = null,
}) {
  const [rawAtlasText, jsonText] = await Promise.all([
    readFile(atlasPath, "utf8"),
    readFile(jsonPath, "utf8"),
  ]);
  // Spine's 3.8 atlas reader expects a blank line before the first page.
  const atlasText = rawAtlasText.startsWith("\n")
    ? rawAtlasText
    : `\n${rawAtlasText}`;

  const images = new Map();
  for (const pageName of pageNames(atlasText)) {
    images.set(pageName, await loadImage(join(dirname(atlasPath), pageName)));
  }

  const atlas = new spine.TextureAtlas(atlasText, (pageName) => {
    const image = images.get(pageName);
    if (!image) {
      throw new Error(`missing Spine texture page: ${pageName}`);
    }
    return new spine.canvas.CanvasTexture(image);
  });

  const data = new spine.SkeletonJson(
    new spine.AtlasAttachmentLoader(atlas),
  ).readSkeletonData(JSON.parse(jsonText));
  const skeleton = new spine.Skeleton(data);
  const defaultSkin = data.defaultSkin?.name ?? "default";
  try {
    skeleton.setSkinByName(defaultSkin);
  } catch {
    // Skeleton without a named skin still renders its setup attachments.
  }
  skeleton.setToSetupPose();

  const animationNames = (data.animations ?? []).map((item) => item.name);
  const animationName = animation ?? preferredAnimation(animationNames);
  if (animationName) {
    const item = data.animations.find(
      (candidate) => candidate.name === animationName,
    );
    const duration = item?.duration ?? 0;
    const state = new spine.AnimationState(new spine.AnimationStateData(data));
    state.setAnimation(0, animationName, true);
    state.update(time ?? Math.min(0.2, duration * 0.2));
    state.apply(skeleton);
  }
  skeleton.updateWorldTransform();

  const offset = new spine.Vector2();
  const bounds = new spine.Vector2();
  skeleton.getBounds(offset, bounds);
  const padding = 24;
  const scale = Math.min(
    (size - padding * 2) / Math.max(bounds.x, 1),
    (size - padding * 2) / Math.max(bounds.y, 1),
  );

  const canvas = createCanvas(size, size);
  const context = canvas.getContext("2d");
  context.clearRect(0, 0, size, size);
  context.save();
  context.translate(size / 2, size / 2);
  context.scale(scale, -scale);
  context.translate(
    -(offset.x + bounds.x / 2),
    -(offset.y + bounds.y / 2),
  );
  new spine.canvas.SkeletonRenderer(context).draw(skeleton);
  context.restore();

  await mkdir(dirname(outPath), { recursive: true });
  await writeFile(outPath, canvas.toBuffer("image/png"));

  return {
    animation: animationName,
    animations: animationNames,
    width: bounds.x,
    height: bounds.y,
    scale,
    size,
  };
}

async function main() {
  const args = process.argv.slice(2);
  const value = (name, fallback = null) => {
    const index = args.indexOf(name);
    return index >= 0 && args[index + 1] ? args[index + 1] : fallback;
  };
  const result = await renderSpine({
    jsonPath: value("--json"),
    atlasPath: value("--atlas"),
    outPath: value("--out"),
    size: Number(value("--size", "512")),
    animation: value("--animation"),
    time: value("--time") === null ? null : Number(value("--time")),
  });
  process.stdout.write(`${JSON.stringify(result)}\n`);
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  main().catch((error) => {
    process.stderr.write(`${error.stack ?? error}\n`);
    process.exit(1);
  });
}
