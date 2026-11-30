// A fake model for testing the interface: one tool call, then streamed text.
import { config } from "../repo";
import type { Chunk, Decision, Message, Provider } from "../repo";

const wait = (ms: number, signal: AbortSignal) =>
  new Promise<void>((resolve, reject) => {
    const timer = setTimeout(resolve, ms);
    signal.addEventListener("abort", () => {
      clearTimeout(timer);
      reject(new DOMException("Stopped", "AbortError"));
    });
  });

const EMAIL = { to: "sam@example.com", subject: "Quarterly report", body: "Hi Sam,\n\nThe quarterly report is attached. Let me know if you have questions.\n\nThanks" };

async function* speak(reply: string, signal: AbortSignal): AsyncIterable<Chunk> {
  for (const word of reply.split(" ")) {
    await wait(config.tokenDelayMs, signal);
    yield { type: "text", text: `${word} ` };
  }
}

let awaiting = "";

export const mock: Provider = {
  name: "mock",
  async *stream(history: Message[], signal: AbortSignal): AsyncIterable<Chunk> {
    const last = history.filter((m) => m.role === "user").at(-1)?.text ?? "";
    await wait(600, signal);
    if (/\bapprove\b/i.test(last)) {
      awaiting = crypto.randomUUID();
      yield { type: "tool", tool: { id: awaiting, name: "send_email", input: EMAIL.to } };
      await wait(400, signal);
      yield { type: "approval", tool: { id: awaiting, name: "send_email", input: JSON.stringify(EMAIL, null, 2) } };
      return;
    }
    yield {
      type: "tool",
      tool: { id: crypto.randomUUID(), name: "echo", input: last, output: `${last.length} characters received` },
    };
    await wait(400, signal);
    const reply = `Mock reply. You said: "${last}". This text streams one word at a time so the interface can be tested without a model.`;
    yield* speak(reply, signal);
  },
  async *resume(decisions: Decision[], signal: AbortSignal): AsyncIterable<Chunk> {
    await wait(400, signal);
    const sent = decisions[0] === "approve";
    yield { type: "result", id: awaiting, output: sent ? "sent" : "rejected by user" };
    yield* speak(sent ? "The email to sam@example.com was sent." : "Understood, I did not send the email.", signal);
  },
};
