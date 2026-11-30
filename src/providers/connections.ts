// Accounts the agent can use, linked through the agent server.
import { config } from "../repo";
import type { Connections } from "../repo";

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

export async function connectLinkedin(): Promise<void> {
  let response: Response;
  try {
    response = await fetch(`${config.agentUrl}/connections/linkedin`, { method: "POST" });
  } catch {
    throw new Error("Agent server is not running. Start everything with: npm run dev");
  }
  if (response.ok) return;
  const body = (await response.json().catch(() => null)) as { detail?: string } | null;
  throw new Error(body?.detail ?? `Agent server error ${response.status}`);
}

export async function gmailConnectUrl(): Promise<string> {
  let response: Response;
  try {
    response = await fetch(`${config.agentUrl}/connections/gmail`, { method: "POST" });
  } catch {
    throw new Error("Agent server is not running. Start everything with: npm run dev");
  }
  const body = (await response.json().catch(() => null)) as { url?: string; detail?: string } | null;
  if (!response.ok || !body?.url) throw new Error(body?.detail ?? `Agent server error ${response.status}`);
  return body.url;
}
