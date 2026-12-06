// Layer 5: service. The rules of one conversation turn. Imports: providers.
import { deleteChat, getProvider, listChats, loadMessages, newChat, openChat, saveMessages, spent, threadId } from "../providers";

export {
  accountConnectUrl,
  reportIssue,
  addSecret,
  connectionsEnabled,
  connectLinkedin,
  deleteSecret,
  fetchConnections,
  fetchHarness,
  fetchLoop,
  fetchRun,
  startRun,
  fetchPreferences,
  fetchSecrets,
  openBrowser,
  providerLabel,
  savePreferences,
  saveSecret,
} from "../providers";
import type { Chunk, Decision, Message, ToolCall } from "../providers";

export { madeFile } from "./files";
export type { MadeFile } from "./files";
export { hasCardNumber, spotSecret, withoutSecret } from "./secrets";
export type { SpottedSecret } from "./secrets";

export type { ChatSummary, Connections, Decision, HarnessVersion, HarnessView, LoopAttempt, LoopEvent, LoopGate, LoopIssue, LoopRate, LoopRun, LoopStage, LoopState, LinkedAccount, Message, NewSecret, Role, SecretEntry, SecretRequest, ToolCall } from "../providers";

export { deleteChat, listChats, loadMessages, newChat, openChat, threadId };

function upsert(tools: ToolCall[], tool: ToolCall): ToolCall[] {
  if (!tools.some((t) => t.id === tool.id)) return [...tools, tool];
  return tools.map((t) => (t.id === tool.id ? { ...t, ...tool } : t));
}

function apply(reply: Message, chunk: Chunk): Message {
  switch (chunk.type) {
    case "text":
      return { ...reply, text: reply.text + chunk.text };
    case "tool":
      return { ...reply, tools: upsert(reply.tools, chunk.tool) };
    case "approval": {
      const tools = upsert(reply.tools, chunk.tool);
      const row = tools.find((t) => t.id === chunk.tool.id)!;
      return { ...reply, tools: [...tools.filter((t) => t !== row), { ...row, status: "pending-approval" }] };
    }
    case "result":
      return { ...reply, tools: reply.tools.map((t) => (t.id === chunk.id ? { ...t, output: chunk.output } : t)) };
  }
}

export function recordDecision(messages: Message[], toolId: string, decision: Decision): Message[] {
  const status = decision === "approve" ? "approved" : "rejected";
  return messages.map((m, i) =>
    i === messages.length - 1
      ? { ...m, tools: m.tools.map((t) => (t.id === toolId ? spent({ ...t, status }) : t)) }
      : m,
  );
}

// A declined secret request the user filled in after all. Kept, so it still shows after a reload.
export function recordLateSave(messages: Message[], toolId: string): Message[] {
  const next = messages.map((m) => ({
    ...m,
    tools: m.tools.map((t) => (t.id === toolId ? { ...t, status: "approved" as const, output: "Saved to vault." } : t)),
  }));
  saveMessages(threadId(), next);
  return next;
}

// The abort reason for a page that is going away. Its turn runs on at the agent and is picked up
// again on the next load, so nothing is saved over the turn's place in the chat.
export const LEAVING = "leaving";

async function play(
  chat: string,
  base: Message[],
  start: Message,
  chunks: () => AsyncIterable<Chunk>,
  onChange: (messages: Message[]) => void,
  signal: AbortSignal,
): Promise<Message[]> {
  let reply: Message = { ...start, pending: true };
  const emit = () => onChange([...base, reply]);
  saveMessages(chat, [...base, reply]);
  emit();

  try {
    for await (const chunk of chunks()) {
      reply = apply(reply, chunk);
      emit();
    }
  } catch (error) {
    if (signal.reason === LEAVING) return [...base, reply];
    const stopped = error instanceof DOMException && error.name === "AbortError";
    if (!stopped) reply = { ...reply, text: `${reply.text}\n[error] ${error instanceof Error ? error.message : String(error)}` };
  }

  reply = { ...reply, text: reply.text.trimEnd(), pending: false };
  const done = [...base, reply];
  onChange(done);
  saveMessages(chat, done);
  return done;
}

export function runTurn(
  history: Message[],
  text: string,
  onChange: (messages: Message[]) => void,
  signal: AbortSignal,
): Promise<Message[]> {
  const user: Message = { id: crypto.randomUUID(), role: "user", text, tools: [], pending: false };
  const reply: Message = { id: crypto.randomUUID(), role: "assistant", text: "", tools: [], pending: true };
  const base = [...history, user];
  return play(threadId(), base, reply, () => getProvider().stream(base, signal), onChange, signal);
}

export function resumeTurn(
  history: Message[],
  decisions: Decision[],
  onChange: (messages: Message[]) => void,
  signal: AbortSignal,
): Promise<Message[]> {
  const last = history[history.length - 1];
  return play(
    threadId(),
    history.slice(0, -1),
    { ...last, text: `${last.text}${last.text ? "\n" : ""}` },
    () => {
      const provider = getProvider();
      if (!provider.resume) throw new Error(`The ${provider.name} provider cannot resume.`);
      return provider.resume(decisions, signal);
    },
    onChange,
    signal,
  );
}

// A turn the page left while it ran: the chat was saved with the reply as it stood when the turn
// began, so the turn's events, read again from the first, rebuild it. Whether it ran on or ended.
export function rejoinTurn(history: Message[], onChange: (messages: Message[]) => void, signal: AbortSignal): Promise<Message[]> {
  const chat = threadId();
  return play(
    chat,
    history.slice(0, -1),
    history[history.length - 1],
    () => {
      const provider = getProvider();
      if (!provider.attach) throw new Error("This reply stopped when the page reloaded.");
      return provider.attach(chat, signal);
    },
    onChange,
    signal,
  );
}

export function leftRunning(messages: Message[]): boolean {
  return messages.at(-1)?.pending ?? false;
}

// Stops the agent's side of the chat's turn. The page's own reading stops with its abort signal.
export function stopTurn(chat: string): void {
  void getProvider().stop?.(chat);
}
