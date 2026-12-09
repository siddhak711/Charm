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

// Where a message came from: the web page, a text to Charm's number, or a note of something that happened
// (a new email, a text to the person) that the gatekeeper woke the conversation for.
export type Source = "web" | "imessage" | "note";

export interface Message {
  id: string;
  role: Role;
  text: string;
  tools: ToolCall[];
  pending: boolean;
  source?: Source;
  // For a note: what it came through, such as "gmail".
  via?: string;
  // When the turn this message started began, in seconds since 1970, if known.
  time?: number;
}

export type Chunk =
  | { type: "text"; text: string }
  | { type: "tool"; tool: ToolCall }
  | { type: "approval"; tool: ToolCall }
  | { type: "result"; id: string; output: string };

// A model backend the page runs turns on itself.
export interface Provider {
  name: string;
  stream(history: Message[], signal: AbortSignal): AsyncIterable<Chunk>;
  resume?(decisions: Decision[], signal: AbortSignal): AsyncIterable<Chunk>;
}

// One step of the conversation: what started a turn, what the turn did, and its end.
export type Step =
  // `time`: seconds since 1970 when the turn started. Missing on turns saved before it was recorded.
  | { type: "user"; text: string; source: Source; via?: string; time?: number }
  | { type: "resume"; decisions: Decision[] }
  | Chunk
  | { type: "error"; message: string }
  | { type: "end" }
  // An answer that came too late: what it was for no longer waits. Nothing ran.
  | { type: "refused"; message: string };

// A step with its place in the conversation, counted from the very first.
export type Entry = Step & { at: number };

// The one ongoing conversation. Every screen shows the same one: the web page, and texts to Charm.
export interface Conversation {
  // The last `turns` turns, then each new step as it happens, until the signal aborts.
  follow(turns: number, signal: AbortSignal): AsyncIterable<Entry>;
  say(text: string): Promise<void>;
  // Decisions on the approvals waiting, in the order they were asked, with the id of each one answered.
  answer(decisions: Decision[], ids: string[]): Promise<void>;
  stop(): Promise<void>;
}

export type Effort = "low" | "medium" | "high" | "xhigh" | "max";

export interface Config {
  provider: string;
  model: string;
  effort: Effort;
  system: string;
  tokenDelayMs: number;
  // Where the page keeps the conversation when it runs a model itself, with no agent server.
  feedKey: string;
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
export type LoopStage = "discover" | "replay" | "propose" | "promote";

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
