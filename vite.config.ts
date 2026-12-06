import { defineConfig, loadEnv } from "vite";
import type { Connect, Plugin, ProxyOptions } from "vite";
import react from "@vitejs/plugin-react";

const PREFIX = "/api/anthropic";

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
  // With a model key present, the agent is the default: it runs on OpenRouter, and Anthropic's key serves
  // grading and review. VITE_PROVIDER picks another: "anthropic" (the bare model) or "mock" (a fake model).
  const provider = env.VITE_PROVIDER || (key || env.OPENROUTER_API_KEY ? "agent" : "mock");
  const agentPort = env.CHARM_AGENT_PORT || "8123";
  const improvePort = env.CHARM_IMPROVE_PORT || "8124";
  const agentProxy: Record<string, ProxyOptions> = {
    "/api/agent": {
      target: `http://127.0.0.1:${agentPort}`,
      rewrite: (path) => path.slice("/api/agent".length),
    },
    "/api/improve": {
      target: `http://127.0.0.1:${improvePort}`,
      rewrite: (path) => path.slice("/api/improve".length),
    },
  };
  return {
    plugins: [react(), anthropicProxy(key)],
    define: { "import.meta.env.VITE_PROVIDER": JSON.stringify(provider) },
    server: { port: 5173, proxy: agentProxy },
    preview: { proxy: agentProxy },
  };
});
