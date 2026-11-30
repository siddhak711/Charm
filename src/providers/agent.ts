// The Charm agent: a deepagents server in agent/, reached through the dev proxy.
// It streams one JSON event per line.
import { config, threadId } from "../repo";
import type { Chunk, Message, Provider } from "../repo";

type AgentEvent =
  | { type: "text"; text: string }
  | { type: "tool"; id: string; name: string; input: string }
  | { type: "tool_result"; id: string; output: string }
  | { type: "error"; message: string };

const NOT_RUNNING = "Agent server is not running. Start everything with: npm run dev";

function toChunk(event: AgentEvent): Chunk {
  switch (event.type) {
    case "text":
      return { type: "text", text: event.text };
    case "tool":
      return { type: "tool", tool: { id: event.id, name: event.name, input: event.input } };
    case "tool_result":
      return { type: "result", id: event.id, output: event.output };
    case "error":
      throw new Error(event.message);
  }
}

export const agent: Provider = {
  name: "agent",
  async *stream(history: Message[], signal: AbortSignal): AsyncIterable<Chunk> {
    const message = history.filter((m) => m.role === "user").at(-1)?.text ?? "";
    let response: Response;
    try {
      response = await fetch(`${config.agentUrl}/chat`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ thread_id: threadId(), message }),
        signal,
      });
    } catch (error) {
      if (signal.aborted) throw error;
      throw new Error(NOT_RUNNING);
    }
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
  },
};
