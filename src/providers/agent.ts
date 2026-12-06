// The Charm agent: a deepagents server in agent/, reached through the dev proxy.
// It streams one JSON event per line.
import { config, threadId } from "../repo";
import type { Chunk, Decision, Message, Provider } from "../repo";

// Where the person downloads a file from the agent's files folder.
export function fileUrl(path: string): string {
  return `${config.agentUrl}/files/${path.split("/").map(encodeURIComponent).join("/")}`;
}

type AgentEvent =
  | { type: "text"; text: string }
  | { type: "tool"; id: string; name: string; input: string }
  | { type: "approval"; id: string; name: string; input: string }
  | { type: "secret_request"; id: string; name: string; input: string; token: string; label: string; kind: string; domain: string }
  | { type: "tool_result"; id: string; output: string }
  | { type: "error"; message: string };

const NOT_RUNNING = "Agent server is not running. Start everything with: npm run dev";

function toChunk(event: AgentEvent): Chunk {
  switch (event.type) {
    case "text":
      return { type: "text", text: event.text };
    case "tool":
      return { type: "tool", tool: { id: event.id, name: event.name, input: event.input } };
    case "approval":
      return { type: "approval", tool: { id: event.id, name: event.name, input: event.input } };
    case "secret_request": {
      const secret = { token: event.token, label: event.label, kind: event.kind, domain: event.domain };
      return { type: "approval", tool: { id: event.id, name: event.name, input: event.input, secret } };
    }
    case "tool_result":
      return { type: "result", id: event.id, output: event.output };
    case "error":
      throw new Error(event.message);
  }
}

async function* events(path: string, body: object | null, signal: AbortSignal): AsyncIterable<Chunk> {
  let response: Response;
  try {
    response = await fetch(`${config.agentUrl}${path}`, {
      method: body ? "POST" : "GET",
      headers: body ? { "content-type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined,
      signal,
    });
  } catch (error) {
    if (signal.aborted) throw error;
    throw new Error(NOT_RUNNING);
  }
  if (response.status === 404 && !body) throw new Error("This reply was lost when the agent server restarted.");
  if (!response.ok || !response.body) {
    throw new Error(response.status >= 500 ? NOT_RUNNING : `Agent server error ${response.status}`);
  }

  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;
    const lines = buffer.split("\n");
    buffer = lines.pop() ?? "";
    for (const line of lines) if (line.trim()) yield toChunk(JSON.parse(line) as AgentEvent);
  }
  if (buffer.trim()) yield toChunk(JSON.parse(buffer) as AgentEvent);
}

export const agent: Provider = {
  name: "agent",
  stream(history: Message[], signal: AbortSignal): AsyncIterable<Chunk> {
    const message = history.filter((m) => m.role === "user").at(-1)?.text ?? "";
    return events("/chat", { thread_id: threadId(), message }, signal);
  },
  resume(decisions: Decision[], signal: AbortSignal): AsyncIterable<Chunk> {
    return events("/resume", { thread_id: threadId(), decisions }, signal);
  },
  attach(chat: string, signal: AbortSignal): AsyncIterable<Chunk> {
    return events(`/turn/${encodeURIComponent(chat)}`, null, signal);
  },
  async stop(chat: string): Promise<void> {
    await fetch(`${config.agentUrl}/turn/${encodeURIComponent(chat)}/stop`, { method: "POST" }).catch(() => undefined);
  },
};

// The user flagging a problem in the chat on screen. Goes into that chat's trace for the review
// step; the agent never sees it.
export async function reportIssue(problem: string, wanted: string): Promise<void> {
  let response: Response;
  try {
    response = await fetch(`${config.agentUrl}/report`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ thread_id: threadId(), problem, wanted }),
    });
  } catch {
    throw new Error(NOT_RUNNING);
  }
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    throw new Error(typeof body?.detail === "string" ? body.detail : `Agent server error ${response.status}`);
  }
}
