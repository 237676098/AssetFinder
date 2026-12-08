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

async function loadSkeletonData(jsonPath, atlasPath, premultipliedAlpha) {
  const [rawAtlasText, jsonText] = await Promise.all([
    readFile(atlasPath, "utf8"),
    readFile(jsonPath, "utf8"),
  ]);
  const atlasText = (
    rawAtlasText.startsWith("\n") ? rawAtlasText : `\n${rawAtlasText}`
  ).replace(/^[ \t]*(?:pma|scale)\s*:[^\r\n]*(?:\r?\n)?/gim, "");
  const images = new Map();
  for (const pageName of pageNames(atlasText)) {
    let image = await loadImage(join(dirname(atlasPath), pageName));
    if (premultipliedAlpha) {
      image = straightenAlpha(image);
    }
    images.set(pageName, image);
  }
  const atlas = new spine.TextureAtlas(atlasText, (pageName) => {
    const image = images.get(pageName);
    if (!image) {
      throw new Error(`missing Spine texture page: ${pageName}`);
    }
    return new spine.canvas.CanvasTexture(image);
  });
  return new spine.SkeletonJson(
    new spine.AtlasAttachmentLoader(atlas),
  ).readSkeletonData(JSON.parse(jsonText));
}

function straightenAlpha(image) {
  const canvas = createCanvas(image.width, image.height);
  const context = canvas.getContext("2d");
  context.drawImage(image, 0, 0);
  const pixels = context.getImageData(0, 0, image.width, image.height);
  const data = pixels.data;
  for (let offset = 0; offset < data.length; offset += 4) {
    const alpha = data[offset + 3];
    if (alpha === 0 || alpha === 255) {
      continue;
    }
    for (let channel = 0; channel < 3; channel++) {
      data[offset + channel] = Math.min(
        255,
        Math.round((data[offset + channel] * 255) / alpha),
      );
    }
  }
  context.putImageData(pixels, 0, 0);
  return canvas;
}

function createSkeleton(data, skinName = null) {
  const skeleton = new spine.Skeleton(data);
  const defaultSkin = skinName ?? data.defaultSkin?.name ?? "default";
  try {
    skeleton.setSkinByName(defaultSkin);
  } catch {
    // Skeleton without a named skin still renders its setup attachments.
  }
  skeleton.setToSetupPose();
  return skeleton;
}

function applyFrame(skeleton, data, animation, time) {
  if (!animation) {
    return;
  }
  const item = data.animations.find((candidate) => candidate.name === animation);
  if (!item) {
    return;
  }
  const state = new spine.AnimationState(new spine.AnimationStateData(data));
  state.setAnimation(0, animation, true);
  state.update(time);
  state.apply(skeleton);
}

function renderFrame(data, { animation, time, size, skin = null }) {
  const skeleton = createSkeleton(data, skin);
  applyFrame(skeleton, data, animation, time);
  skeleton.updateWorldTransform();

  const offset = new spine.Vector2();
  const bounds = new spine.Vector2();
  skeleton.getBounds(offset, bounds);
  const padding = Math.max(16, Math.round(size * 0.05));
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
  const renderer = new spine.canvas.SkeletonRenderer(context);
  renderer.triangleRendering = true;
  renderer.draw(skeleton);
  context.restore();

  const pixels = context.getImageData(0, 0, size, size).data;
  let alpha = 0;
  let minX = size;
  let minY = size;
  let maxX = 0;
  let maxY = 0;
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      if (pixels[(y * size + x) * 4 + 3] > 16) {
        alpha++;
        if (x < minX) minX = x;
        if (y < minY) minY = y;
        if (x > maxX) maxX = x;
        if (y > maxY) maxY = y;
      }
    }
  }
  const area = alpha ? (maxX - minX + 1) * (maxY - minY + 1) : 0;
  const bbox = alpha
    ? { x: minX, y: minY, width: maxX - minX + 1, height: maxY - minY + 1 }
    : { x: 0, y: 0, width: 0, height: 0 };
  return {
    canvas,
    alpha,
    area,
    bbox,
    density: area ? alpha / area : 0,
    bounds: { width: bounds.x, height: bounds.y },
  };
}

const SCORE_SIZE = 160;
const BASE_ANIMATION = /^(idle|run|walk|fly|default|stand|loop)$/i;

function animationPriority(name) {
  const lower = String(name).toLowerCase();
  if (BASE_ANIMATION.test(lower)) return 0;
  if (lower.includes("idle")) return 1;
  if (/(run|walk|move|fly)/.test(lower)) return 2;
  if (/(show|appear|open|loop|stand)/.test(lower)) return 3;
  return 4;
}

function candidateFrames(data, animation, time) {
  if (animation !== null || time !== null) {
    return [{ animation: animation ?? null, time: time ?? 0 }];
  }
  const animations = [...(data.animations ?? [])].sort((left, right) => {
    const priority = animationPriority(left.name) - animationPriority(right.name);
    if (priority !== 0) return priority;
    return (right.duration ?? 0) - (left.duration ?? 0);
  });
  // setup pose 永远是候选：很多动画的首帧为空或只显示局部。
  const frames = [{ animation: null, time: 0 }];
  for (const item of animations) {
    const duration = item.duration ?? 0;
    const points = duration > 0
      ? animationPriority(item.name) <= 2
        ? [0, 0.25, 0.5, 0.75, 0.9, 0.99]
        : [0.25, 0.5, 0.75, 0.99]
      : [0];
    for (const point of points) {
      frames.push({ animation: item.name, time: point * duration });
      if (frames.length >= 64) break;
    }
    if (frames.length >= 64) break;
  }
  return frames;
}

const ANALYSIS_POINTS = [0, 0.1, 0.25, 0.5, 0.75, 0.9, 0.99];

export async function analyzeSpine({
  jsonPath,
  atlasPath,
  size = 256,
  premultipliedAlpha = false,
}) {
  const data = await loadSkeletonData(jsonPath, atlasPath, premultipliedAlpha);
  const frames = [];
  for (const item of data.animations ?? []) {
    const duration = item.duration ?? 0;
    const points = duration > 0 ? ANALYSIS_POINTS : [0];
    for (const point of points) {
      const time = point * duration;
      const frame = renderFrame(data, { animation: item.name, time, size });
      frames.push({
        animation: item.name,
        duration,
        time,
        alpha: frame.alpha,
        area: frame.area,
        bbox: frame.bbox,
        density: frame.density,
      });
    }
  }
  const setup = renderFrame(data, { animation: null, time: 0, size });
  frames.push({
    animation: null,
    duration: 0,
    time: 0,
    alpha: setup.alpha,
    area: setup.area,
    bbox: setup.bbox,
    density: setup.density,
  });
  return {
    size,
    animations: (data.animations ?? []).map((item) => ({
      name: item.name,
      duration: item.duration,
    })),
    frames,
  };
}

export async function renderSpine({
  jsonPath,
  atlasPath,
  outPath,
  size = 512,
  animation = null,
  time = null,
  premultipliedAlpha = false,
}) {
  const data = await loadSkeletonData(jsonPath, atlasPath, premultipliedAlpha);
  const frames = candidateFrames(data, animation, time);
  const candidates = frames.length;
  let best = null;
  let maxAlpha = 0;
  if (frames.length === 1) {
    // 显式指定 animation/time 时直接渲染，不做启发式选择。
    const frame = frames[0];
    best = { frame, result: renderFrame(data, { ...frame, size: SCORE_SIZE }), score: 0 };
    maxAlpha = best.result.alpha;
  } else {
    const rendered = frames.map((frame) => {
      const result = renderFrame(data, { ...frame, size: SCORE_SIZE });
      if (result.alpha > maxAlpha) {
        maxAlpha = result.alpha;
      }
      return { frame, result };
    });
    const isPreferred = (entry) =>
      entry.frame.animation === null ||
      animationPriority(entry.frame.animation) <= 2;
    for (const entry of rendered) {
      // 优先帧（idle/run/walk/fly/setup）只要达到最大不透明度的 90%
      // 就优先；否则退回全候选里 alpha 最大的帧，避免选中局部特效帧。
      const completePreferred =
        isPreferred(entry) && entry.result.alpha >= maxAlpha * 0.9;
      const score =
        (completePreferred ? 1e9 : 0) +
        entry.result.alpha * 1e6 +
        entry.result.area;
      if (best === null || score > best.score) {
        best = { ...entry, score };
      }
    }
    // 所有候选都为空时，逐个 skin 的 setup pose 再试一次。
    if (best.result.alpha === 0) {
      for (const skin of data.skins ?? []) {
        const result = renderFrame(data, {
          animation: null,
          time: 0,
          skin: skin.name,
          size: SCORE_SIZE,
        });
        if (result.alpha > 0) {
          best = {
            frame: { animation: null, time: 0, skin: skin.name },
            result,
            score: 0,
          };
          break;
        }
      }
    }
  }
  if (!best) {
    best = {
      frame: { animation: null, time: 0 },
      result: { alpha: 0, area: 0, bounds: { width: 0, height: 0 } },
      score: 0,
    };
  }
  const final = renderFrame(data, { ...best.frame, size });
  const outDir = dirname(outPath);
  await mkdir(outDir, { recursive: true });
  await writeFile(outPath, final.canvas.toBuffer("image/png"));

  return {
    animation: best.frame.animation,
    animations: (data.animations ?? []).map((item) => item.name),
    time: best.frame.time,
    alpha: best.result.alpha,
    maxAlpha,
    candidates,
    width: final.bounds.width,
    height: final.bounds.height,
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
