// Layer 5: service. The rules of one conversation turn. Imports: providers.
import { clearMessages, getProvider, loadMessages, saveMessages } from "../providers";

export { providerLabel } from "../providers";
import type { Chunk, Message } from "../providers";

export type { Message, Role, ToolCall } from "../providers";

export function loadHistory(): Message[] {
  return loadMessages();
}

export function resetHistory(): void {
  clearMessages();
}

function apply(reply: Message, chunk: Chunk): Message {
  switch (chunk.type) {
    case "text":
      return { ...reply, text: reply.text + chunk.text };
    case "tool":
      return { ...reply, tools: [...reply.tools, chunk.tool] };
    case "result":
      return { ...reply, tools: reply.tools.map((t) => (t.id === chunk.id ? { ...t, output: chunk.output } : t)) };
  }
}

export async function runTurn(
  history: Message[],
  text: string,
  onChange: (messages: Message[]) => void,
  signal: AbortSignal,
): Promise<Message[]> {
  const user: Message = { id: crypto.randomUUID(), role: "user", text, tools: [], pending: false };
  let reply: Message = { id: crypto.randomUUID(), role: "assistant", text: "", tools: [], pending: true };
  const base = [...history, user];
  const emit = () => onChange([...base, reply]);
  emit();

  try {
    for await (const chunk of getProvider().stream(base, signal)) {
      reply = apply(reply, chunk);
      emit();
    }
  } catch (error) {
    const stopped = error instanceof DOMException && error.name === "AbortError";
    if (!stopped) reply = { ...reply, text: `${reply.text}\n[error] ${error instanceof Error ? error.message : String(error)}` };
  }

  reply = { ...reply, text: reply.text.trimEnd(), pending: false };
  const done = [...base, reply];
  onChange(done);
  saveMessages(done);
  return done;
}
