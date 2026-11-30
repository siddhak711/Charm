// Layer 3: repo. Stored data: the saved conversation. Imports: config.
import { config } from "../config";
import type { Message } from "../config";

export { config } from "../config";
export type { Chunk, Config, Connections, Decision, Message, Provider, Role, SecretEntry, SecretRequest, ToolCall } from "../config";

export function loadMessages(): Message[] {
  try {
    const raw = localStorage.getItem(config.storageKey);
    const saved: Message[] = raw ? JSON.parse(raw) : [];
    return saved.map((m) => ({
      ...m,
      pending: false,
      tools: m.tools.map((t) => (t.status === "pending-approval" ? { ...t, status: "rejected", secret: undefined } : t)),
    }));
  } catch {
    return [];
  }
}

export function saveMessages(messages: Message[]): void {
  try {
    localStorage.setItem(config.storageKey, JSON.stringify(messages));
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
