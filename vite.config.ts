import { execFile } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { defineConfig, loadEnv } from "vite";
import type { Connect, Plugin, ProxyOptions } from "vite";
import react from "@vitejs/plugin-react";

const PREFIX = "/api/anthropic";
const DASHBOARD = "/evals/dashboard.html";

// The Evals tab shows the eval dashboard. It is built from the saved runs each time the tab
// loads, so it is always current. If building fails (no Python, no runs yet) the last page
// written is shown, and failing that a note saying how to make the first run.
function evalsDashboard(runsDir: string | undefined): Plugin {
  const agent = resolve(process.cwd(), "agent");
  const page = resolve(runsDir || resolve(agent, "evals", "runs"), "dashboard.html");
  const note = (reason: string) =>
    `<!doctype html><meta charset="utf-8"><title>Charm evals</title>` +
    `<body style="font:14px system-ui;margin:40px;color:#666;color-scheme:light dark">` +
    `<p>No eval dashboard yet.</p><p>Run a suite first: <code>npm run eval -- run smoke</code></p>` +
    `<p style="font-size:12px">${reason.replace(/[<>&]/g, "")}</p></body>`;
  const serve: Connect.NextHandleFunction = (req, res, next) => {
    if (req.method !== "GET" || !req.url || req.url.split("?")[0] !== DASHBOARD) return next();
    const env = { ...process.env, ...(runsDir ? { CHARM_EVAL_RUNS_DIR: runsDir } : {}) };
    execFile("python3", ["-m", "charm_evals", "dashboard"], { cwd: agent, env, timeout: 120_000 }, (error, _out, stderr) => {
      res.setHeader("content-type", "text/html; charset=utf-8");
      res.setHeader("cache-control", "no-store");
      res.end(existsSync(page) ? readFileSync(page) : note(error ? String(stderr || error.message).slice(0, 400) : ""));
    });
  };
  return {
    name: "charm-evals-dashboard",
    configureServer: (server) => void server.middlewares.use(serve),
    configurePreviewServer: (server) => void server.middlewares.use(serve),
  };
}

// The Anthropic API key lives only in this Node process. The browser calls
// /api/anthropic and this proxy adds the key on the way out.
function anthropicProxy(key: string | undefined): Plugin {
  const guard: Connect.NextHandleFunction = (_req, res, next) => {
    if (key) return next();
    res.statusCode = 401;
    res.setHeader("content-type", "application/json");
    res.end(
      JSON.stringify({
        type: "error",
        error: { type: "authentication_error", message: "ANTHROPIC_API_KEY is not set" },
      }),
    );
  };
  const proxy: Record<string, ProxyOptions> = {
    [PREFIX]: {
      target: "https://api.anthropic.com",
      changeOrigin: true,
      rewrite: (path) => path.slice(PREFIX.length),
      configure: (server) => {
        server.on("proxyReq", (request) => {
          for (const header of ["origin", "referer", "cookie", "authorization", "anthropic-dangerous-direct-browser-access"])
            request.removeHeader(header);
          request.setHeader("x-api-key", key ?? "");
        });
      },
    },
  };
  return {
    name: "charm-anthropic-proxy",
    config: () => ({ server: { proxy }, preview: { proxy } }),
    configureServer: (server) => void server.middlewares.use(PREFIX, guard),
    configurePreviewServer: (server) => void server.middlewares.use(PREFIX, guard),
  };
}

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  const key = env.ANTHROPIC_API_KEY || undefined;
  // With a key present, the agent is the default. VITE_PROVIDER picks another:
  // "anthropic" (the bare model) or "mock" (a fake model).
  const provider = env.VITE_PROVIDER || (key ? "agent" : "mock");
  const agentPort = env.CHARM_AGENT_PORT || "8123";
  const agentProxy: Record<string, ProxyOptions> = {
    "/api/agent": {
      target: `http://127.0.0.1:${agentPort}`,
      rewrite: (path) => path.slice("/api/agent".length),
    },
  };
  return {
    plugins: [react(), anthropicProxy(key), evalsDashboard(env.CHARM_EVAL_RUNS_DIR || undefined)],
    define: { "import.meta.env.VITE_PROVIDER": JSON.stringify(provider) },
    server: { port: 5173, proxy: agentProxy },
    preview: { proxy: agentProxy },
  };
});
