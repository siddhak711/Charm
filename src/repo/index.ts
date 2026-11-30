// Layer 3: repo. Stored data: the saved conversation. Imports: config.
import { config } from "../config";
import type { Message, ToolCall } from "../config";

export { config } from "../config";
export type { Chunk, Config, Connections, Decision, LinkedAccount, Message, NewSecret, Provider, Role, SecretEntry, SecretRequest, ToolCall } from "../config";

// What is kept of a secret request once it is answered: its name and site, never its token.
export function spent(tool: ToolCall): ToolCall {
  return tool.secret ? { ...tool, secret: { ...tool.secret, token: "" } } : tool;
}

export function loadMessages(): Message[] {
  try {
    const raw = localStorage.getItem(config.storageKey);
    const saved: Message[] = raw ? JSON.parse(raw) : [];
    return saved.map((m) => ({
      ...m,
      pending: false,
      tools: m.tools.map((t) => spent(t.status === "pending-approval" ? { ...t, status: "rejected" } : t)),
    }));
  } catch {
    return [];
  }
}

export function saveMessages(messages: Message[]): void {
  try {
    const kept = messages.map((m) => ({ ...m, tools: m.tools.map(spent) }));
    localStorage.setItem(config.storageKey, JSON.stringify(kept));
  } catch {
    // Storage unavailable: the conversation simply is not kept.
  }
}

// The agent server keeps each conversation under this id. Clearing starts a new one.
export function threadId(): string {
  try {
    const saved = localStorage.getItem(config.threadKey);
    if (saved) return saved;
    const fresh = crypto.randomUUID();
    localStorage.setItem(config.threadKey, fresh);
    return fresh;
  } catch {
    return "default";
  }
}

export function clearMessages(): void {
  try {
    localStorage.removeItem(config.storageKey);
    localStorage.removeItem(config.threadKey);
  } catch {
    // Nothing to clear.
  }
}
