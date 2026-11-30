// Layer 4: providers. The outside world: model backends. Imports: repo.
import { config } from "../repo";
import type { Provider } from "../repo";
import { anthropic } from "./anthropic";
import { mock } from "./mock";

export { clearMessages, config, loadMessages, saveMessages } from "../repo";
export type { Chunk, Config, Message, Provider, Role, ToolCall } from "../repo";

const registry: Record<string, Provider> = { [mock.name]: mock, [anthropic.name]: anthropic };

export function getProvider(name: string = config.provider): Provider {
  const provider = registry[name];
  if (!provider) throw new Error(`Unknown provider "${name}". Known: ${Object.keys(registry).join(", ")}`);
  return provider;
}

export function providerLabel(): string {
  return config.provider === anthropic.name ? config.model : config.provider;
}
