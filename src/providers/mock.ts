// A fake model for testing the interface: one tool call, then streamed text.
import { config } from "../repo";
import type { Chunk, Message, Provider } from "../repo";

const wait = (ms: number, signal: AbortSignal) =>
  new Promise<void>((resolve, reject) => {
    const timer = setTimeout(resolve, ms);
    signal.addEventListener("abort", () => {
      clearTimeout(timer);
      reject(new DOMException("Stopped", "AbortError"));
    });
  });

export const mock: Provider = {
  name: "mock",
  async *stream(history: Message[], signal: AbortSignal): AsyncIterable<Chunk> {
    const last = history.filter((m) => m.role === "user").at(-1)?.text ?? "";
    await wait(600, signal);
    yield {
      type: "tool",
      tool: { id: crypto.randomUUID(), name: "echo", input: last, output: `${last.length} characters received` },
    };
    await wait(400, signal);
    const reply = `Mock reply. You said: "${last}". This text streams one word at a time so the interface can be tested without a model.`;
    for (const word of reply.split(" ")) {
      await wait(config.tokenDelayMs, signal);
      yield { type: "text", text: `${word} ` };
    }
  },
};
