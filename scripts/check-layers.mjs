#!/usr/bin/env node
// Enforces the layer rules in AGENTS.md. Run: npm run layers
// 1. A file may import only from its own layer or the layer directly before it.
// 2. A cross-layer import must target the layer's index, never a file inside it.
// 3. Each layer may use only the npm packages listed for it below.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join, relative, resolve, sep } from "node:path";

export const LAYERS = ["types", "config", "repo", "providers", "service", "runtime", "ui", "interface"];
const PACKAGES = {
  types: [],
  config: [],
  repo: [],
  providers: ["@anthropic-ai/sdk"],
  service: [],
  runtime: ["react"],
  ui: ["react", "motion", "lucide-react", "@fontsource-variable/geist", "@fontsource-variable/geist-mono"],
  interface: ["react", "react-dom"],
};

const root = resolve(process.argv[2] ?? "src");
const errors = [];

const walk = (dir) =>
  readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    return statSync(path).isDirectory() ? walk(path) : [path];
  });

const IMPORT = /(?:import|export)\s+(?:type\s+)?(?:[^'"`;]*?\sfrom\s+)?["']([^"']+)["']|import\(\s*["']([^"']+)["']\s*\)/g;

for (const file of walk(root)) {
  const rel = relative(root, file);
  const parts = rel.split(sep);
  if (parts.length === 1) {
    if (!rel.endsWith(".d.ts")) errors.push(`${rel}: files must live inside a layer folder`);
    continue;
  }
  const layer = parts[0];
  const index = LAYERS.indexOf(layer);
  if (index === -1) {
    errors.push(`${rel}: "${layer}" is not a layer (${LAYERS.join(" → ")})`);
    continue;
  }
  if (!/\.(ts|tsx|mts|js|jsx|mjs)$/.test(file)) continue;

  const source = readFileSync(file, "utf8").replace(/\/\*[\s\S]*?\*\/|^\s*\/\/.*$/gm, "");
  for (const match of source.matchAll(IMPORT)) {
    const spec = match[1] ?? match[2];
    if (!spec.startsWith(".")) {
      const name = spec.startsWith("@") ? spec.split("/").slice(0, 2).join("/") : spec.split("/")[0];
      if (!PACKAGES[layer].includes(name)) errors.push(`${rel}: layer "${layer}" may not use package "${name}"`);
      continue;
    }
    const target = relative(root, resolve(dirname(file), spec)).split(sep);
    const targetLayer = target[0];
    if (targetLayer === layer) continue;
    const targetIndex = LAYERS.indexOf(targetLayer);
    if (targetIndex === -1) {
      errors.push(`${rel}: import "${spec}" leaves the layer folders`);
    } else if (targetIndex > index) {
      errors.push(`${rel}: "${layer}" may not import the later layer "${targetLayer}"`);
    } else if (targetIndex < index - 1) {
      errors.push(`${rel}: "${layer}" skips to "${targetLayer}"; it may only import "${LAYERS[index - 1]}"`);
    } else if (target.length > 1 && target[1] !== "index") {
      errors.push(`${rel}: import "${spec}" reaches inside "${targetLayer}"; import "../${targetLayer}" instead`);
    }
  }
}

if (errors.length) {
  console.error(errors.join("\n"));
  console.error(`\n${errors.length} layer violation(s). Order: ${LAYERS.join(" → ")}`);
  process.exit(1);
}
console.log(`layers ok: ${LAYERS.join(" → ")}`);
