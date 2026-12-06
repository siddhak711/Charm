// Layer 6: runtime. Live state while the app is running. Imports: service.
import { useCallback, useRef, useState } from "react";
import { loadHistory, recordDecision, recordLateSave, resetHistory, resumeTurn, runTurn } from "../service";
import type { Decision, Message } from "../service";

export { hasCardNumber, madeFile, providerLabel, spotSecret, withoutSecret } from "../service";
export type { SpottedSecret } from "../service";
export { addSecret, saveSecret, useVault } from "./vault";
export type { VaultState } from "./vault";
export { useConnections } from "./connections";
export type { ConnectionsState } from "./connections";
export type { Decision, Message, NewSecret, Role, SecretEntry, SecretRequest, ToolCall } from "../service";

export interface Chat {
  messages: Message[];
  busy: boolean;
  awaitingApproval: boolean;
  send(text: string): void;
  decide(toolId: string, decision: Decision): void;
  // A declined secret request was filled in after all: record it and tell the agent.
  secretSaved(toolId: string, label: string): void;
  stop(): void;
  reset(): void;
}

export function useChat(): Chat {
  const [messages, setMessages] = useState<Message[]>(loadHistory);
  const [busy, setBusy] = useState(false);
  const latest = useRef(messages);
  const abort = useRef<AbortController | null>(null);
  const decided = useRef(new Map<string, Decision>());
  const awaitingApproval = messages.at(-1)?.tools.some((t) => t.status === "pending-approval") ?? false;

  const update = useCallback((next: Message[]) => {
    latest.current = next;
    setMessages(next);
  }, []);

  const run = useCallback((start: (signal: AbortSignal) => Promise<Message[]>) => {
    const controller = new AbortController();
    abort.current = controller;
    setBusy(true);
    void start(controller.signal).finally(() => {
      abort.current = null;
      setBusy(false);
    });
  }, []);

  const send = useCallback(
    (text: string) => {
      const trimmed = text.trim();
      const last = latest.current.at(-1);
      if (!trimmed || abort.current || last?.tools.some((t) => t.status === "pending-approval")) return;
      run((signal) => runTurn(latest.current, trimmed, update, signal));
    },
    [run, update],
  );

  const decide = useCallback(
    (toolId: string, decision: Decision) => {
      if (abort.current) return;
      decided.current.set(toolId, decision);
      const next = recordDecision(latest.current, toolId, decision);
      update(next);
      const batch = next.at(-1)!.tools.filter((t) => t.status === "pending-approval" || decided.current.has(t.id));
      if (batch.some((t) => t.status === "pending-approval")) return;
      const decisions = batch.map((t) => decided.current.get(t.id)!);
      decided.current.clear();
      run((signal) => resumeTurn(next, decisions, update, signal));
    },
    [run, update],
  );

  const secretSaved = useCallback(
    (toolId: string, label: string) => {
      update(recordLateSave(latest.current, toolId));
      // The agent was told the request was declined, so it needs to hear that it can go on.
      send(`I have now saved "${label}" to the vault. Please continue.`);
    },
    [send, update],
  );

  const stop = useCallback(() => abort.current?.abort(), []);

  const reset = useCallback(() => {
    abort.current?.abort();
    decided.current.clear();
    resetHistory();
    update([]);
  }, [update]);

  return { messages, busy, awaitingApproval, send, decide, secretSaved, stop, reset };
}
