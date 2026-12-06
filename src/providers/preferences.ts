// The person's switches, kept by the agent server.
import { config } from "../repo";

export interface Preferences {
  // Approvals answer themselves, except sending an email or message and handing in coursework.
  bypass: boolean;
}

export async function fetchPreferences(): Promise<Preferences | null> {
  try {
    const response = await fetch(`${config.agentUrl}/preferences`);
    if (!response.ok) return null;
    return (await response.json()) as Preferences;
  } catch {
    return null;
  }
}

export async function savePreferences(next: Preferences): Promise<Preferences> {
  let response: Response;
  try {
    response = await fetch(`${config.agentUrl}/preferences`, {
      method: "PUT",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(next),
    });
  } catch {
    throw new Error("Agent server is not running. Start everything with: npm run dev");
  }
  if (!response.ok) throw new Error(`Agent server error ${response.status}`);
  return (await response.json()) as Preferences;
}
