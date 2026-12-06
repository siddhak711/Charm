// Layer 6: runtime. Live state while the app is running. Imports: service.
import { useCallback, useEffect, useRef, useState } from "react";
import { LEAVING, deleteChat, leftRunning, listChats, loadMessages, newChat, openChat, recordDecision, recordLateSave, rejoinTurn, resumeTurn, runTurn, stopTurn, threadId } from "../service";
import type { ChatSummary, Decision, Message } from "../service";

export { hasCardNumber, madeFile, providerLabel, reportIssue, spotSecret, withoutSecret } from "../service";
export type { SpottedSecret } from "../service";
export { addSecret, saveSecret, useVault } from "./vault";
export type { VaultState } from "./vault";
export { useConnections } from "./connections";
export { STAGES, useHarness } from "./harness";
export type { HarnessState } from "./harness";
export type { ConnectionsState } from "./connections";
export { useBypass } from "./preferences";
export type { BypassState } from "./preferences";
export type { ChatSummary, Decision, HarnessVersion, HarnessView, LoopAttempt, LoopEvent, LoopGate, LoopIssue, LoopRate, LoopRun, LoopStage, LoopState, Message, NewSecret, Role, SecretEntry, SecretRequest, ToolCall } from "../service";

export interface Chat {
  messages: Message[];
  busy: boolean;
  awaitingApproval: boolean;
  send(text: string): void;
  decide(toolId: string, decision: Decision): void;
  // A declined secret request was filled in after all: record it and tell the agent.
  secretSaved(toolId: string, label: string): void;
  stop(): void;
  // Saved chats, most recent first, and the one on screen. Each chat is its own agent thread.
  chats: ChatSummary[];
  chatId: string;
  newChat(): void;
  open(id: string): void;
  // Deletes a chat, the one on screen unless another is named, and stops any turn still running in it.
  remove(id?: string): void;
}

export function useChat(): Chat {
  const [messages, setMessages] = useState<Message[]>(() => loadMessages());
  const [chats, setChats] = useState<ChatSummary[]>(listChats);
  const [chatId, setChatId] = useState(threadId);
  const shown = useRef(chatId);
  const [busy, setBusy] = useState(false);
  const latest = useRef(messages);
  // The turn running in each chat. Leaving a chat does not stop its turn.
  const runs = useRef(new Map<string, AbortController>());
  const decided = useRef(new Map<string, Decision>());
  // Chats off screen, kept as they were last drawn: a turn still running keeps drawing here, and a
  // request waiting for approval stays open, with its secret form, for when the user comes back.
  // Storage alone would show it declined.
  const parked = useRef(new Map<string, { messages: Message[]; decided: Map<string, Decision> }>());
  const awaitingApproval = messages.at(-1)?.tools.some((t) => t.status === "pending-approval") ?? false;

  const update = useCallback((next: Message[]) => {
    latest.current = next;
    setMessages(next);
  }, []);

  // A turn draws on screen while its chat is shown, and into its parked copy while it is not.
  const run = useCallback((start: (signal: AbortSignal, onChange: (next: Message[]) => void) => Promise<Message[]>) => {
    const controller = new AbortController();
    const chat = shown.current;
    runs.current.set(chat, controller);
    setBusy(true);
    const onChange = (next: Message[]) => {
      if (runs.current.get(chat) !== controller) return;
      if (shown.current === chat) update(next);
      else parked.current.set(chat, { messages: next, decided: new Map() });
    };
    void start(controller.signal, onChange).finally(() => {
      if (runs.current.get(chat) === controller) runs.current.delete(chat);
      setBusy(runs.current.has(shown.current));
      setChats(listChats());
    });
  }, [update]);

  // A chat that was left mid-turn by a reload picks its turn back up when it is shown.
  const rejoin = useCallback(
    (messages: Message[]) => {
      if (leftRunning(messages) && !runs.current.has(shown.current)) run((signal, onChange) => rejoinTurn(messages, onChange, signal));
    },
    [run],
  );

  useEffect(() => {
    rejoin(latest.current);
    // Leaving the page leaves every turn running at the agent, to be picked up on the next load.
    const leave = () => runs.current.forEach((controller) => controller.abort(LEAVING));
    window.addEventListener("pagehide", leave);
    return () => window.removeEventListener("pagehide", leave);
  }, [rejoin]);

  const send = useCallback(
    (text: string) => {
      const trimmed = text.trim();
      const last = latest.current.at(-1);
      if (!trimmed || runs.current.has(shown.current) || last?.tools.some((t) => t.status === "pending-approval")) return;
      run((signal, onChange) => runTurn(latest.current, trimmed, onChange, signal));
    },
    [run],
  );

  const decide = useCallback(
    (toolId: string, decision: Decision) => {
      if (runs.current.has(shown.current)) return;
      decided.current.set(toolId, decision);
      const next = recordDecision(latest.current, toolId, decision);
      update(next);
      const batch = next.at(-1)!.tools.filter((t) => t.status === "pending-approval" || decided.current.has(t.id));
      if (batch.some((t) => t.status === "pending-approval")) return;
      const decisions = batch.map((t) => decided.current.get(t.id)!);
      decided.current.clear();
      run((signal, onChange) => resumeTurn(next, decisions, onChange, signal));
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

  const stop = useCallback(() => {
    const controller = runs.current.get(shown.current);
    if (!controller) return;
    stopTurn(shown.current);
    controller.abort();
  }, []);

  const show = useCallback(
    (switchTo: () => void) => {
      if (latest.current.length) parked.current.set(shown.current, { messages: latest.current, decided: decided.current });
      switchTo();
      shown.current = threadId();
      const kept = parked.current.get(shown.current);
      parked.current.delete(shown.current);
      decided.current = kept?.decided ?? new Map();
      setChatId(shown.current);
      setBusy(runs.current.has(shown.current));
      setChats(listChats());
      const next = kept?.messages ?? loadMessages(shown.current);
      update(next);
      if (!kept) rejoin(next);
    },
    [update, rejoin],
  );

  const startNew = useCallback(() => show(newChat), [show]);
  const open = useCallback((id: string) => id !== shown.current && show(() => openChat(id)), [show]);
  const remove = useCallback(
    (id: string = shown.current) => {
      stopTurn(id);
      runs.current.get(id)?.abort();
      runs.current.delete(id);
      parked.current.delete(id);
      if (id !== shown.current) {
        deleteChat(id);
        setChats(listChats());
        return;
      }
      latest.current = [];
      show(() => deleteChat(id));
    },
    [show],
  );

  return { messages, busy, awaitingApproval, send, decide, secretSaved, stop, chats, chatId, newChat: startNew, open, remove };
}
