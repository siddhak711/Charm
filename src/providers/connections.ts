// Accounts the agent can use, linked through the agent server.
import { config } from "../repo";
import type { Connections, LinkedAccount } from "../repo";

export function connectionsEnabled(): boolean {
  return config.provider === "agent";
}

export async function fetchConnections(): Promise<Connections | null> {
  try {
    const response = await fetch(`${config.agentUrl}/connections`);
    if (!response.ok) return null;
    return (await response.json()) as Connections;
  } catch {
    return null;
  }
}

async function post(path: string): Promise<{ url?: string }> {
  let response: Response;
  try {
    response = await fetch(`${config.agentUrl}${path}`, { method: "POST" });
  } catch {
    throw new Error("Agent server is not running. Start everything with: npm run dev");
  }
  const body = (await response.json().catch(() => null)) as { url?: string; detail?: string } | null;
  if (!response.ok) throw new Error(body?.detail ?? `Agent server error ${response.status}`);
  return body ?? {};
}

// Starts a sign-in in a browser window on the machine the agent runs on.
export async function connectLinkedin(): Promise<void> {
  await post("/connections/linkedin");
}

// Shows the agent's own browser in a window, for signing in to the sites it should reach.
export async function openBrowser(): Promise<void> {
  await post("/connections/browser");
}

// A sign-in link for Gmail, Drive, Calendar or Granola.
export async function accountConnectUrl(account: LinkedAccount): Promise<string> {
  const { url } = await post(`/connections/${account}`);
  if (!url) throw new Error("Agent server returned no sign-in link");
  return url;
}
