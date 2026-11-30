// The vault: secrets go straight from the form to the agent server. They are never kept in
// the conversation, in page state beyond the form, or in browser storage.
import { config } from "../repo";
import type { NewSecret, SecretEntry } from "../repo";

const NOT_RUNNING = "Agent server is not running. Start everything with: npm run dev";

async function call(path: string, init?: RequestInit): Promise<unknown> {
  let response: Response;
  try {
    response = await fetch(`${config.agentUrl}${path}`, init);
  } catch {
    throw new Error(NOT_RUNNING);
  }
  const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
  if (response.ok) return body;
  throw new Error(typeof body?.detail === "string" ? body.detail : `Agent server error ${response.status}`);
}

export async function saveSecret(token: string, username: string, value: string): Promise<void> {
  await call("/vault/fill", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ token, username, value }),
  });
}

export async function addSecret(secret: NewSecret): Promise<void> {
  await call("/vault", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(secret),
  });
}

export async function fetchSecrets(): Promise<SecretEntry[]> {
  return (await call("/vault")) as SecretEntry[];
}

export async function deleteSecret(id: string): Promise<void> {
  await call(`/vault/${encodeURIComponent(id)}`, { method: "DELETE" });
}
