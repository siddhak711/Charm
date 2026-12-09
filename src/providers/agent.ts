// The Charm agent: a deepagents server in agent/, reached through the dev proxy. It keeps the one
// conversation, and streams it to every page as one JSON step per line.
import { config } from "../repo";
import type { Conversation, Decision, Entry, Step } from "../repo";

// Where the person downloads a file from the agent's files folder.
export function fileUrl(path: string): string {
  return `${config.agentUrl}/files/${path.split("/").map(encodeURIComponent).join("/")}`;
}

type AgentEvent =
  | { type: "user"; text: string; source: "web" | "imessage"; time?: number }
  | { type: "note"; source: string; sender: string; title: string; verdict: string; time?: number }
  | { type: "resume"; decisions: Decision[] }
  | { type: "text"; text: string }
  | { type: "tool"; id: string; name: string; input: string }
  | { type: "approval"; id: string; name: string; input: string }
  | { type: "secret_request"; id: string; name: string; input: string; token?: string; label: string; kind: string; domain: string }
  | { type: "tool_result"; id: string; output: string }
  | { type: "error"; message: string }
  | { type: "end" }
  | { type: "refused"; message: string };

const NOT_RUNNING = "Agent server is not running. Start everything with: npm run dev";
// How long to wait before reading the conversation again after the server went away.
const RETRY_MS = 2000;

function toStep(event: AgentEvent): Step {
  switch (event.type) {
    case "tool":
      return { type: "tool", tool: { id: event.id, name: event.name, input: event.input } };
    case "approval":
      return { type: "approval", tool: { id: event.id, name: event.name, input: event.input } };
    case "secret_request": {
      // No token after a restart: the form it opened is gone, so it shows as already answered.
      const secret = { token: event.token ?? "", label: event.label, kind: event.kind, domain: event.domain };
      return { type: "approval", tool: { id: event.id, name: event.name, input: event.input, secret } };
    }
    case "tool_result":
      return { type: "result", id: event.id, output: event.output };
    case "note":
      // Starts a turn like a message does, shown as what arrived rather than as something the person said.
      return { type: "user", text: [event.sender, event.title].filter(Boolean).join(": ") || "Something arrived", source: "note", via: event.source, time: event.time };
    default:
      return event;
  }
}

async function post(path: string, body: object): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(`${config.agentUrl}${path}`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch {
    throw new Error(NOT_RUNNING);
  }
  if (!response.ok) {
    const detail = ((await response.json().catch(() => null)) as { detail?: unknown } | null)?.detail;
    throw new Error(typeof detail === "string" ? detail : response.status >= 500 ? NOT_RUNNING : `Agent server error ${response.status}`);
  }
  return response;
}

// Starts a turn. The reply is read from the conversation like any other, so this one stream is dropped.
async function start(path: string, body: object): Promise<void> {
  const response = await post(path, body);
  await response.body?.cancel();
}

const wait = (ms: number, signal: AbortSignal) =>
  new Promise<void>((resolve) => {
    const timer = setTimeout(resolve, ms);
    signal.addEventListener("abort", () => (clearTimeout(timer), resolve()), { once: true });
  });

// The server sends at least a blank line every 10 seconds. Hearing nothing for this long means the
// connection is gone, even when a proxy in between keeps it looking open.
const SILENCE_MS = 25000;

async function* lines(response: Response): AsyncIterable<{ at: number } & AgentEvent> {
  const reader = response.body!.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    let timer: ReturnType<typeof setTimeout> | undefined;
    const silence = new Promise<never>((_, reject) => {
      timer = setTimeout(() => reject(new Error("The agent server went quiet.")), SILENCE_MS);
    });
    const { value, done } = await Promise.race([reader.read(), silence]).finally(() => clearTimeout(timer)).catch((error) => {
      void reader.cancel();
      throw error;
    });
    if (done) return;
    buffer += value;
    const parts = buffer.split("\n");
    buffer = parts.pop() ?? "";
    for (const line of parts) if (line.trim()) yield JSON.parse(line);
  }
}

export const agent: Conversation = {
  // Reads on through server restarts and dropped connections, from the step after the last one seen.
  async *follow(turns: number, signal: AbortSignal): AsyncIterable<Entry> {
    let next = -1;
    while (!signal.aborted) {
      const query = next < 0 ? `turns_back=${turns}` : `since=${next}`;
      try {
        const response = await fetch(`${config.agentUrl}/feed?${query}`, { signal });
        if (response.ok && response.body) {
          for await (const { at, ...event } of lines(response)) {
            next = at + 1;
            yield { ...toStep(event as AgentEvent), at };
          }
        }
      } catch {
        // The server stopped or the page is leaving. Try again unless it is the page.
      }
      await wait(RETRY_MS, signal);
    }
  },
  say: (text) => start("/chat", { message: text }),
  answer: (decisions, ids) => start("/resume", { decisions, ids }),
  async stop() {
    await fetch(`${config.agentUrl}/stop`, { method: "POST" }).catch(() => undefined);
  },
};

// The user flagging a problem in the conversation. Goes into its trace for the review step; the
// agent never sees it.
export async function reportIssue(problem: string, wanted: string): Promise<void> {
  await post("/report", { problem, wanted });
}
