// Layer 3: repo. Stored data: the conversation, when the page runs a model itself. Imports: config.
// With the agent server the conversation lives there, and every screen reads it from there.
import { config } from "../config";
import type { Step, ToolCall } from "../config";

export { config } from "../config";
export type { Chunk, Config, Conversation, Entry, Connections, Decision, HarnessVersion, HarnessView, LoopAttempt, LoopEvent, LoopGate, LoopIssue, LoopRate, LoopRun, LoopStage, LoopState, LinkedAccount, Message, NewSecret, Provider, Role, SecretEntry, SecretRequest, Source, Step, ToolCall } from "../config";

// What is kept of a secret request once it is answered: its name and site, never its token.
export function spent(tool: ToolCall): ToolCall {
  return tool.secret ? { ...tool, secret: { ...tool.secret, token: "" } } : tool;
}

export function loadSteps(): Step[] {
  try {
    const raw = localStorage.getItem(config.feedKey);
    return raw ? (JSON.parse(raw) as Step[]) : [];
  } catch {
    return [];
  }
}

export function saveSteps(steps: Step[]): void {
  try {
    localStorage.setItem(config.feedKey, JSON.stringify(steps));
  } catch {
    // Storage unavailable: the conversation simply is not kept.
  }
}
