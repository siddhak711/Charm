#!/usr/bin/env node
// Starts the web app, the agent server and the self-improvement loop's server together. Ctrl+C stops all three.
import { spawn } from "node:child_process";

const children = [
  spawn("npx", ["vite", ...process.argv.slice(2)], { stdio: "inherit" }),
  spawn("uv", ["run", "--directory", "agent", "python", "-m", "charm_agent"], { stdio: "inherit" }),
  spawn("uv", ["run", "--directory", "agent", "python", "-m", "charm_improve", "serve"], { stdio: "inherit" }),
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
