// Layer 2: config. Settings read from the environment. Imports: types.
import type { Config, Effort } from "../types";

export type { ChatSummary, Chunk, Config, Connections, Decision, HarnessVersion, HarnessView, LoopAttempt, LoopEvent, LoopGate, LoopIssue, LoopRate, LoopRun, LoopStage, LoopState, LinkedAccount, Message, NewSecret, Provider, Role, SecretEntry, SecretRequest, ToolCall } from "../types";

// This project runs on Claude Haiku alone: a setting naming any other model stops the app.
function haikuOnly(model: string): string {
  if (!model.toLowerCase().includes("haiku")) throw new Error(`${model} is not a Haiku model. This project uses Claude Haiku only.`);
  return model;
}

export const config: Config = {
  provider: import.meta.env.VITE_PROVIDER ?? "mock",
  model: haikuOnly(import.meta.env.VITE_ANTHROPIC_MODEL ?? "claude-haiku-5-5"),
  effort: (import.meta.env.VITE_ANTHROPIC_EFFORT ?? "medium") as Effort,
  system: import.meta.env.VITE_SYSTEM_PROMPT ?? "",
  tokenDelayMs: Number(import.meta.env.VITE_TOKEN_DELAY_MS ?? 25),
  storageKey: "charm.conversation",
  threadKey: "charm.thread",
  chatsKey: "charm.chats",
  agentUrl: "/api/agent",
  improveUrl: "/api/improve",
};
