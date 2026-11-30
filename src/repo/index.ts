// Layer 3: repo. Stored data: the saved conversation. Imports: config.
import { config } from "../config";
import type { Message } from "../config";

export { config } from "../config";
export type { Chunk, Config, Message, Provider, Role, ToolCall } from "../config";

export function loadMessages(): Message[] {
  try {
    const raw = localStorage.getItem(config.storageKey);
    const saved: Message[] = raw ? JSON.parse(raw) : [];
    return saved.map((m) => ({ ...m, pending: false }));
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

export function clearMessages(): void {
  try {
    localStorage.removeItem(config.storageKey);
  } catch {
    // Nothing to clear.
  }
}
