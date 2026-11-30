// Claude through the Anthropic API. Requests go to the local dev proxy
// (see vite.config.ts), which adds the real API key. The key never reaches
// the browser.
import Anthropic from "@anthropic-ai/sdk";
import { config } from "../repo";
import type { Chunk, Message, Provider } from "../repo";

const client = new Anthropic({
  baseURL: `${location.origin}/api/anthropic`,
  apiKey: "added-by-dev-proxy",
  dangerouslyAllowBrowser: true,
});

function toParams(history: Message[]): Anthropic.Beta.BetaMessageParam[] {
  return history
    .filter((message) => message.text.trim() !== "")
    .map((message) => ({ role: message.role, content: message.text }));
}

function explain(error: unknown): Error {
  if (error instanceof Anthropic.AuthenticationError)
    return new Error("API key missing or invalid. Put ANTHROPIC_API_KEY in .env.local and restart the dev server.");
  if (error instanceof Anthropic.RateLimitError) return new Error("Rate limited by Anthropic. Try again shortly.");
  if (error instanceof Anthropic.APIError) return new Error(`Anthropic API error ${error.status ?? ""}: ${error.message}`);
  return error instanceof Error ? error : new Error(String(error));
}

export const anthropic: Provider = {
  name: "anthropic",
  async *stream(history: Message[], signal: AbortSignal): AsyncIterable<Chunk> {
    try {
      const stream = client.beta.messages.stream(
        {
          model: config.model,
          max_tokens: 64000,
          thinking: { type: "adaptive" },
          output_config: { effort: config.effort },
          betas: ["server-side-fallback-2026-07-01"],
          fallbacks: "default",
          ...(config.system ? { system: config.system } : {}),
          messages: toParams(history),
        },
        { signal },
      );

      for await (const event of stream) {
        if (event.type === "content_block_delta" && event.delta.type === "text_delta")
          yield { type: "text", text: event.delta.text };
      }

      const final = await stream.finalMessage();
      if (final.stop_reason === "refusal")
        yield { type: "text", text: `\n[refused${final.stop_details?.category ? `: ${final.stop_details.category}` : ""}]` };
      if (final.stop_reason === "max_tokens") yield { type: "text", text: "\n[cut off: output limit reached]" };
    } catch (error) {
      if (signal.aborted) return;
      throw explain(error);
    }
  },
};
