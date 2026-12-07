// Layer 4: providers. The outside world: model backends. Imports: repo.
import { config } from "../repo";
import type { Provider } from "../repo";
export { agent, fileUrl, reportIssue } from "./agent";
import { anthropic } from "./anthropic";
import { mock } from "./mock";

export { config, loadSteps, saveSteps, spent } from "../repo";
export { accountConnectUrl, connectionsEnabled, connectLinkedin, fetchConnections, openBrowser } from "./connections";
export { addSecret, deleteSecret, fetchSecrets, saveSecret } from "./vault";
export { fetchHarness, fetchLoop, fetchRun, startRun } from "./harness";
export { fetchPreferences, savePreferences } from "./preferences";
export type { Preferences } from "./preferences";
export type { Chunk, Config, Conversation, Entry, Connections, Decision, HarnessVersion, HarnessView, LoopAttempt, LoopEvent, LoopGate, LoopIssue, LoopRate, LoopRun, LoopStage, LoopState, LinkedAccount, Message, NewSecret, Provider, Role, SecretEntry, SecretRequest, Source, Step, ToolCall } from "../repo";

// The agent server keeps the conversation itself. These are the models the page runs turns on itself.
const registry: Record<string, Provider> = { [mock.name]: mock, [anthropic.name]: anthropic };

export const AGENT = "agent";

export function getProvider(name: string = config.provider): Provider {
  const provider = registry[name];
  if (!provider) throw new Error(`Unknown provider "${name}". Known: ${[...Object.keys(registry), AGENT].join(", ")}`);
  return provider;
}

export function providerLabel(): string {
  if (config.provider === anthropic.name) return config.model;
  if (config.provider === AGENT) return "deepagents";
  return config.provider;
}
