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
  improveUrl: string;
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

// The agent as built now, for the Harness tab.
export interface HarnessView {
  model: string;
  harness_version: string | null;
  git_sha: string | null;
  tools: string[];
  // The file and planning tools deepagents gives every agent.
  built_in: string[];
  // Tools that wait for the person to approve.
  waits: string[];
  instructions: string;
  memory: Record<string, string>;
  memory_left_out: string[];
  // What the harness version in use changes: tool prompts it rewrites, skills it adds.
  prompts: string[];
  skills: string[];
}

// The self-improvement loop's stages, in order.
export type LoopStage = "discover" | "reproduce" | "propose" | "replay" | "promote";

export interface LoopRate {
  passed: number;
  scored: number;
}

// What the gate said about one proposed change after replaying it.
export interface LoopGate {
  decision: string;
  reasons: string[];
  promoted: boolean;
  candidate_version: string | null;
  scenarios: { id: string; role: string; verdict: string; before: LoopRate; after: LoopRate }[];
}

export interface LoopAttempt {
  number: number;
  // promote, held, reject, or invalid (refused before any test).
  decision: string;
  errors: string[];
  // The change, written for a person to read.
  proposal: string;
  gate: LoopGate | null;
}

export interface LoopIssue {
  id: string;
  title: string;
  problem: string;
  why_it_matters: string;
  evidence: { trace_id: string; quote: string }[];
  count: number;
  first_seen: string;
  last_seen: string;
  status: string;
  meaning: string;
  note?: string;
  scenarios?: { id: string; verdict: string }[];
  cost?: { usd: number; unpriced: number };
  attempts: LoopAttempt[];
}

export interface HarnessVersion {
  version: string;
  parent: string | null;
  created_at: string;
  rationale: string;
}

export interface LoopState {
  traces_read: number;
  issues: LoopIssue[];
  versions: HarnessVersion[];
  log: { at: string; action: string; version?: string }[];
}

export interface LoopEvent {
  stage: LoopStage;
  text: string;
}

// The latest run of the loop, kept after it ends.
export interface LoopRun {
  kind: "discover" | "cycle" | null;
  issue: string | null;
  events: LoopEvent[];
  running: boolean;
  error: string | null;
  total: number;
}
