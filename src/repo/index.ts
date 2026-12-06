// Layer 3: repo. Stored data: the saved conversation. Imports: config.
import { config } from "../config";
import type { ChatSummary, Message, ToolCall } from "../config";

export { config } from "../config";
export type { ChatSummary, Chunk, Config, Connections, Decision, HarnessVersion, HarnessView, LoopAttempt, LoopEvent, LoopGate, LoopIssue, LoopRate, LoopRun, LoopStage, LoopState, LinkedAccount, Message, NewSecret, Provider, Role, SecretEntry, SecretRequest, ToolCall } from "../config";

// What is kept of a secret request once it is answered: its name and site, never its token.
export function spent(tool: ToolCall): ToolCall {
  return tool.secret ? { ...tool, secret: { ...tool.secret, token: "" } } : tool;
}

const messagesKey = (id: string) => `${config.storageKey}.${id}`;

function read<T>(key: string, fallback: T): T {
  try {
    const raw = localStorage.getItem(key);
    return raw ? (JSON.parse(raw) as T) : fallback;
  } catch {
    return fallback;
  }
}

function write(key: string, value: unknown): void {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // Storage unavailable: the chat simply is not kept.
  }
}

// A chat is named after the first thing the user asked in it.
function titleOf(messages: Message[]): string {
  const first = messages.find((m) => m.role === "user")?.text.trim().replace(/\s+/g, " ") ?? "";
  return first.length > 60 ? `${first.slice(0, 59).trimEnd()}…` : first || "New chat";
}

// Before chats had their own keys, the one conversation lived under storageKey. Move it once.
function migrate(): void {
  try {
    const old = localStorage.getItem(config.storageKey);
    if (old === null) return;
    const id = localStorage.getItem(config.threadKey) ?? crypto.randomUUID();
    localStorage.setItem(config.threadKey, id);
    localStorage.setItem(messagesKey(id), old);
    localStorage.removeItem(config.storageKey);
    const messages = JSON.parse(old) as Message[];
    if (messages.length) write(config.chatsKey, [{ id, title: titleOf(messages), updatedAt: Date.now() }, ...listChats()]);
  } catch {
    // Nothing to move.
  }
}
migrate();

// Saved chats, most recent first. A chat appears once something was said in it.
export function listChats(): ChatSummary[] {
  return read<ChatSummary[]>(config.chatsKey, []);
}

// The chat on screen. Its id is the thread the agent server keeps it under, and names its trace.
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

export function openChat(id: string): void {
  try {
    localStorage.setItem(config.threadKey, id);
  } catch {
    // Storage unavailable: stays on the current chat.
  }
}

export function newChat(): void {
  openChat(crypto.randomUUID());
}

// A last message still pending is a turn the page left while it ran; the service picks it back up.
export function loadMessages(id: string = threadId()): Message[] {
  const messages = read<Message[]>(messagesKey(id), []);
  return messages.map((m, i) => ({
    ...m,
    pending: m.pending && i === messages.length - 1,
    tools: m.tools.map((t) => spent(t.status === "pending-approval" ? { ...t, status: "rejected" } : t)),
  }));
}

// Chats deleted while this page is open. A turn still finishing in one must not bring it back.
const deleted = new Set<string>();

// Saves to the chat the turn belongs to, which may no longer be the one on screen.
export function saveMessages(id: string, messages: Message[]): void {
  if (deleted.has(id)) return;
  write(messagesKey(id), messages.map((m) => ({ ...m, tools: m.tools.map(spent) })));
  const others = listChats().filter((c) => c.id !== id);
  write(config.chatsKey, [{ id, title: titleOf(messages), updatedAt: Date.now() }, ...others]);
}

export function deleteChat(id: string): void {
  deleted.add(id);
  try {
    localStorage.removeItem(messagesKey(id));
  } catch {
    // Nothing to delete.
  }
  write(config.chatsKey, listChats().filter((c) => c.id !== id));
  if (id === threadId()) newChat();
}
