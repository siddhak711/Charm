// Layer 5: service. The rules of one conversation turn. Imports: providers.
import { AGENT, agent, config, getProvider, loadSteps, saveSteps, spent } from "../providers";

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
import type { Chunk, Conversation, Decision, Entry, Message, Step, ToolCall } from "../providers";

export { madeFile } from "./files";
export type { MadeFile } from "./files";
export { hasCardNumber, spotSecret, withoutSecret } from "./secrets";
export type { SpottedSecret } from "./secrets";

export type { Connections, Decision, HarnessVersion, HarnessView, LoopAttempt, LoopEvent, LoopGate, LoopIssue, LoopRate, LoopRun, LoopStage, LoopState, LinkedAccount, Message, NewSecret, Role, SecretEntry, SecretRequest, ToolCall } from "../providers";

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

// Answers the approvals still waiting in a reply, in the order they were asked.
function decide(reply: Message, decisions: Decision[]): Message {
  let next = 0;
  const tools = reply.tools.map((t) =>
    t.status === "pending-approval" ? spent({ ...t, status: decisions[next++] === "approve" ? "approved" : "rejected" }) : t,
  );
  return { ...reply, tools };
}

// The conversation as the page shows it, one step further on. A turn's steps all land on the reply its
// first step opened.
export function step(messages: Message[], entry: Entry): Message[] {
  const last = messages.at(-1);
  const reply: Message = last?.role === "assistant" ? last : { id: `a${entry.at}`, role: "assistant", text: "", tools: [], pending: true };
  const before = last?.role === "assistant" ? messages.slice(0, -1) : messages;
  switch (entry.type) {
    case "user": {
      // Approvals left waiting when the person said something new were answered no by it.
      const earlier = last?.role === "assistant" ? [...before, decide(last, last.tools.map(() => "reject"))] : messages;
      const user: Message = { id: `u${entry.at}`, role: "user", text: entry.text, tools: [], pending: false, source: entry.source, via: entry.via, time: entry.time };
      return [...earlier, user, { id: `a${entry.at}`, role: "assistant", text: "", tools: [], pending: true }];
    }
    case "resume":
      return [...before, { ...decide(reply, entry.decisions), text: reply.text ? `${reply.text}\n` : "", pending: true }];
    case "error":
      return [...before, { ...reply, text: `${reply.text}\n[error] ${entry.message}` }];
    case "end":
      return [...before, { ...reply, text: reply.text.trimEnd(), pending: false }];
    case "refused":
      return messages;
    default:
      return [...before, apply(reply, entry)];
  }
}

// The conversation the person sees. A turn the gatekeeper started from something that arrived (an email,
// a Brightspace change) runs out of sight, unless its reply is waiting on the person to approve something.
export function visible(messages: Message[]): Message[] {
  return messages.filter((m, i) => {
    const note = m.source === "note" ? m : messages[i - 1]?.source === "note" && m.role === "assistant" ? messages[i - 1] : null;
    if (!note) return true;
    const reply = note === m ? messages[i + 1] : m;
    return reply?.tools.some((t) => t.status === "pending-approval") ?? false;
  });
}

// The conversation run on a model in the page itself, when there is no agent server. Kept in this
// browser only.
function inPage(): Conversation {
  const steps = loadSteps();
  const listeners = new Set<() => void>();
  let running: AbortController | null = null;
  if (steps.length && steps.at(-1)!.type !== "end") steps.push({ type: "end" });

  const add = (s: Step) => {
    steps.push(s);
    saveSteps(steps.map((x) => (x.type === "approval" ? { ...x, tool: spent(x.tool) } : x)));
    listeners.forEach((wake) => wake());
  };
  const shown = (): Message[] => steps.reduce<Message[]>((m, s, at) => step(m, { ...s, at }), []);

  async function run(opening: Step, chunks: (signal: AbortSignal) => AsyncIterable<Chunk>) {
    if (running) return;
    const controller = (running = new AbortController());
    add(opening);
    try {
      for await (const chunk of chunks(controller.signal)) add(chunk);
    } catch (error) {
      if (!controller.signal.aborted) add({ type: "error", message: error instanceof Error ? error.message : String(error) });
    } finally {
      running = null;
      add({ type: "end" });
    }
  }

  return {
    async *follow(turns: number, signal: AbortSignal) {
      const starts = steps.flatMap((s, at) => (s.type === "user" ? [at] : []));
      let next = starts.length > turns ? starts[starts.length - turns] : 0;
      while (!signal.aborted) {
        while (next < steps.length) yield { ...steps[next], at: next++ };
        await new Promise<void>((resolve) => {
          const wake = () => (listeners.delete(wake), resolve());
          listeners.add(wake);
          signal.addEventListener("abort", wake, { once: true });
        });
      }
    },
    async say(text: string) {
      const provider = getProvider();
      void run({ type: "user", text, source: "web" }, (signal) => provider.stream(shown().slice(0, -1), signal));
    },
    async answer(decisions: Decision[]) {
      const provider = getProvider();
      if (!provider.resume) throw new Error(`The ${provider.name} provider cannot resume.`);
      void run({ type: "resume", decisions }, (signal) => provider.resume!(decisions, signal));
    },
    async stop() {
      running?.abort();
    },
  };
}

let conversation: Conversation | null = null;

// The one conversation this page shows: the agent server's, or one the page runs itself.
export function theConversation(): Conversation {
  return (conversation ??= config.provider === AGENT ? agent : inPage());
}
