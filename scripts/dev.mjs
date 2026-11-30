#!/usr/bin/env node
// Starts the web app and the agent server together. Ctrl+C stops both.
import { spawn } from "node:child_process";

const children = [
  spawn("npx", ["vite", ...process.argv.slice(2)], { stdio: "inherit" }),
  spawn("uv", ["run", "--directory", "agent", "python", "-m", "charm_agent"], { stdio: "inherit" }),
];

let stopping = false;
function stop(code = 0) {
  if (stopping) return;
  stopping = true;
  for (const child of children) child.kill("SIGTERM");
  process.exit(code);
}

for (const child of children) child.on("exit", (code) => stop(code ?? 0));
process.on("SIGINT", () => stop(0));
process.on("SIGTERM", () => stop(0));
