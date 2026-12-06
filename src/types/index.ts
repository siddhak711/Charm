// Layer 1: types. Shapes only. No logic, no imports.
export type Role = "user" | "assistant";

// A request to type a secret into the vault. The token lets this page, and nothing else, fill it.
// It is blanked once the request is answered, so no working token is ever kept.
export interface SecretRequest {
  token: string;
  label: string;
  kind: string;
  domain: string;
}

// What is known about a saved secret. Never the value.
export interface SecretEntry {
  id: string;
  label: string;
  kind: string;
  domain: string;
  username: string;
}

// A secret added by hand from the vault list.
export interface NewSecret {
  label: string;
  kind: string;
  domain: string;
  username: string;
  value: string;
}

export interface ToolCall {
  id: string;
  name: string;
  input: string;
  output?: string;
  status?: "pending-approval" | "approved" | "rejected";
  secret?: SecretRequest;
}

export type Decision = "approve" | "reject";

export interface Message {
  id: string;
  role: Role;
  text: string;
  tools: ToolCall[];
  pending: boolean;
}

export type Chunk =
  | { type: "text"; text: string }
  | { type: "tool"; tool: ToolCall }
  | { type: "approval"; tool: ToolCall }
  | { type: "result"; id: string; output: string };

export interface Provider {
  name: string;
  stream(history: Message[], signal: AbortSignal): AsyncIterable<Chunk>;
  resume?(decisions: Decision[], signal: AbortSignal): AsyncIterable<Chunk>;
  // A chat's turn from its first event, for a page that lost its stream. Only a provider whose turns
  // run apart from the page has one.
  attach?(chat: string, signal: AbortSignal): AsyncIterable<Chunk>;
  stop?(chat: string): Promise<void>;
}

// One saved chat, as the chat list shows it. Its id is the agent's thread id.
export interface ChatSummary {
  id: string;
  title: string;
  updatedAt: number;
}

export type Effort = "low" | "medium" | "high" | "xhigh" | "max";

export interface Config {
  provider: string;
  model: string;
  effort: Effort;
  system: string;
  tokenDelayMs: number;
  storageKey: string;
  threadKey: string;
  chatsKey: string;
  agentUrl: string;
}

// Accounts linked by a sign-in link that opens in a new tab.
export type LinkedAccount = "gmail" | "drive" | "calendar" | "granola";

export interface Connections {
  gmail: { available: boolean; connected: boolean };
  drive: { available: boolean; connected: boolean };
  calendar: { available: boolean; connected: boolean };
  granola: { available: boolean; connected: boolean };
  // The agent's own browser. "connecting" while its window is open for the person to sign in to sites.
  browser: { available: boolean; connecting: boolean; error: string | null };
  linkedin: { available: boolean; connected: boolean; connecting: boolean; error: string | null };
}
