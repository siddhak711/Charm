// Layer 6: runtime. Live state while the app is running. Imports: service.
import { useCallback, useRef, useState } from "react";
import { loadHistory, resetHistory, runTurn } from "../service";
import type { Message } from "../service";

export { providerLabel } from "../service";
export type { Message, Role, ToolCall } from "../service";

export interface Chat {
  messages: Message[];
  busy: boolean;
  send(text: string): void;
  stop(): void;
  reset(): void;
}

export function useChat(): Chat {
  const [messages, setMessages] = useState<Message[]>(loadHistory);
  const [busy, setBusy] = useState(false);
  const latest = useRef(messages);
  const abort = useRef<AbortController | null>(null);

  const update = useCallback((next: Message[]) => {
    latest.current = next;
    setMessages(next);
  }, []);

  const send = useCallback(
    (text: string) => {
      const trimmed = text.trim();
      if (!trimmed || abort.current) return;
      const controller = new AbortController();
      abort.current = controller;
      setBusy(true);
      void runTurn(latest.current, trimmed, update, controller.signal).finally(() => {
        abort.current = null;
        setBusy(false);
      });
    },
    [update],
  );

  const stop = useCallback(() => abort.current?.abort(), []);

  const reset = useCallback(() => {
    abort.current?.abort();
    resetHistory();
    update([]);
  }, [update]);

  return { messages, busy, send, stop, reset };
}
