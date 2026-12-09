// Layer 6: runtime. Live state while the app is running. Imports: service.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { step, theConversation, visible } from "../service";
import type { Decision, Message } from "../service";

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
export type { Decision, HarnessVersion, HarnessView, LoopAttempt, LoopEvent, LoopGate, LoopIssue, LoopRate, LoopRun, LoopStage, LoopState, Message, NewSecret, Role, SecretEntry, SecretRequest, ToolCall } from "../service";

export interface Chat {
  messages: Message[];
  busy: boolean;
  awaitingApproval: boolean;
  // Why the last message or answer did not reach Charm, until the next one does.
  error: string | null;
  send(text: string): void;
  decide(toolId: string, decision: Decision): void;
  // A declined secret request was filled in after all: record it and tell the agent.
  secretSaved(toolId: string, label: string): void;
  stop(): void;
}

// How far back the page shows the one conversation when it opens.
const TURNS_SHOWN = 80;

const reason = (error: unknown) => (error instanceof Error ? error.message : String(error));

// The one conversation, as every screen shows it. A text to Charm appears here as it happens.
export function useChat(): Chat {
  const conversation = useMemo(theConversation, []);
  const [shown, setShown] = useState<Message[]>([]);
  // Answers given here that the conversation has not caught up with yet, and declined vault forms filled
  // in after all. Both only change how the page draws them.
  const [decided, setDecided] = useState<Map<string, Decision>>(() => new Map());
  const [savedLate, setSavedLate] = useState<Set<string>>(() => new Set());
  const [error, setError] = useState<string | null>(null);
  // A message on its way to the server. Until it lands the page counts as busy, so a second submit
  // cannot send it twice and a new message is not cleared from the box unsent.
  const [sending, setSending] = useState(false);
  const inFlight = useRef(false);
  const latest = useRef(shown);
  const answers = useRef(new Map<string, Decision>());
  const forget = useCallback(() => {
    answers.current = new Map();
    setDecided(new Map());
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void (async () => {
      let messages: Message[] = [];
      for await (const entry of conversation.follow(TURNS_SHOWN, controller.signal)) {
        messages = step(messages, entry);
        // Only the page whose answer was refused says so: an old refusal read back on load is not news.
        if (entry.type === "refused" && answers.current.size) setError(entry.message);
        if (entry.type === "resume" || entry.type === "user" || entry.type === "refused") forget();
        latest.current = visible(messages);
        setShown(latest.current);
      }
    })();
    return () => controller.abort();
  }, [conversation, forget]);

  const messages = useMemo(() => {
    if (!decided.size && !savedLate.size) return shown;
    return shown.map((m) => ({
      ...m,
      tools: m.tools.map((t) => {
        const d = t.status === "pending-approval" ? decided.get(t.id) : undefined;
        if (d) return { ...t, status: d === "approve" ? ("approved" as const) : ("rejected" as const) };
        return savedLate.has(t.id) ? { ...t, status: "approved" as const, output: "Saved to vault." } : t;
      }),
    }));
  }, [shown, decided, savedLate]);

  const last = messages.at(-1);
  const busy = (last?.pending ?? false) || sending;
  const awaitingApproval = !busy && (last?.tools.some((t) => t.status === "pending-approval") ?? false);

  // The server queues a message that arrives while a reply runs.
  const say = useCallback(
    (text: string) => {
      inFlight.current = true;
      setSending(true);
      conversation
        .say(text)
        .then(() => setError(null), (e) => setError(reason(e)))
        .finally(() => {
          inFlight.current = false;
          setSending(false);
        });
    },
    [conversation],
  );

  const send = useCallback(
    (text: string) => {
      const trimmed = text.trim();
      if (!trimmed || inFlight.current || latest.current.at(-1)?.pending) return;
      say(trimmed);
    },
    [say],
  );

  const decide = useCallback(
    (toolId: string, decision: Decision) => {
      const waiting = latest.current.at(-1)?.tools.filter((t) => t.status === "pending-approval") ?? [];
      const given = answers.current.set(toolId, decision);
      setDecided(new Map(given));
      if (!waiting.length || !waiting.every((t) => given.has(t.id))) return;
      conversation.answer(waiting.map((t) => given.get(t.id)!), waiting.map((t) => t.id)).then(
        () => setError(null),
        (e) => {
          setError(reason(e));
          forget();
        },
      );
    },
    [conversation, forget],
  );

  const secretSaved = useCallback(
    (toolId: string, label: string) => {
      setSavedLate((before) => new Set(before).add(toolId));
      // The agent was told the request was declined, so it needs to hear that it can go on, even if
      // it is busy with something else now.
      say(`I have now saved "${label}" to the vault. Please continue.`);
    },
    [say],
  );

  const stop = useCallback(() => void conversation.stop(), [conversation]);

  return { messages, busy, awaitingApproval, error, send, decide, secretSaved, stop };
}
