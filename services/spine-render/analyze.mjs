import { analyzeSpine } from "./render.mjs";

function value(name, fallback = null) {
  const index = process.argv.indexOf(name);
  return index >= 0 && process.argv[index + 1] ? process.argv[index + 1] : fallback;
}

const result = await analyzeSpine({
  jsonPath: value("--json"),
  atlasPath: value("--atlas"),
  size: Number(value("--size", "256")),
});
process.stdout.write(`${JSON.stringify(result)}\n`);