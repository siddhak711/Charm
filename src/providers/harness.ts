// The agent as built, from the agent server, and the self-improvement loop, from its own server.
import { config } from "../repo";
import type { HarnessView, LoopRun, LoopState } from "../repo";

async function get<T>(url: string, server: string): Promise<T> {
  let response: Response;
  try {
    response = await fetch(url);
  } catch {
    throw new Error(`The ${server} is not running. Start everything with: npm run dev`);
  }
  const body = (await response.json().catch(() => null)) as (T & { detail?: string }) | null;
  if (!response.ok || body === null) throw new Error(body?.detail ?? `The ${server} answered ${response.status}. Start everything with: npm run dev`);
  return body;
}

export const fetchHarness = () => get<HarnessView>(`${config.agentUrl}/harness`, "agent server");
export const fetchLoop = () => get<LoopState>(`${config.improveUrl}/state`, "loop server");
export const fetchRun = (since: number) => get<LoopRun>(`${config.improveUrl}/run?since=${since}`, "loop server");

// Starts discover, or the loop on one issue. Spends money on the review model and on replays.
export async function startRun(kind: "discover" | "cycle", issue?: string): Promise<void> {
  const response = await fetch(`${config.improveUrl}/run`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ kind, issue: issue ?? null }),
  }).catch(() => null);
  if (!response) throw new Error("The loop server is not running. Start everything with: npm run dev");
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { detail?: string } | null;
    throw new Error(body?.detail ?? `The loop server answered ${response.status}`);
  }
}
