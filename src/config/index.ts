// Layer 2: config. Settings read from the environment. Imports: types.
import type { Config } from "../types";

export type { Chunk, Config, Message, Provider, Role, ToolCall } from "../types";

export const config: Config = {
  provider: import.meta.env.VITE_PROVIDER ?? "mock",
  tokenDelayMs: Number(import.meta.env.VITE_TOKEN_DELAY_MS ?? 25),
  storageKey: "charm.conversation",
};
