#!/usr/bin/env node
// Starts the web app, the agent server and the self-improvement loop's server together. Ctrl+C stops all three.
// When the agent already runs as a background service (scripts/imessage-services.sh), the web app uses that
// one instead: the conversation has one owner, and texts and the page share it.
import { spawn } from "node:child_process";

const SERVICE_PORT = "8125";

async function serviceRunning() {
  try {
    return (await fetch(`http://127.0.0.1:${SERVICE_PORT}/health`, { signal: AbortSignal.timeout(1000) })).ok;
  } catch {
    return false;
  }
}

const service = await serviceRunning();
if (service) console.log(`dev: using the Charm agent already running on port ${SERVICE_PORT}`);
const env = service ? { ...process.env, CHARM_AGENT_PORT: SERVICE_PORT } : process.env;

const children = [
  spawn("npx", ["vite", ...process.argv.slice(2)], { stdio: "inherit", env }),
  ...(service ? [] : [spawn("uv", ["run", "--directory", "agent", "python", "-m", "charm_agent"], { stdio: "inherit" })]),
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
