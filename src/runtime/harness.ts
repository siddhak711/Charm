// The Harness tab's live state: the agent as built, the loop's stored history, and the latest run,
// followed line by line while it goes.
import { useCallback, useEffect, useRef, useState } from "react";
import { fetchHarness, fetchLoop, fetchRun, startRun } from "../service";
import type { HarnessView, LoopEvent, LoopRun, LoopStage, LoopState } from "../service";

export const STAGES: LoopStage[] = ["discover", "reproduce", "propose", "replay", "promote"];

export interface HarnessState {
  harness: HarnessView | null;
  harnessError: string | null;
  loop: LoopState | null;
  loopError: string | null;
  // The latest run: every line so far, whether it is still going, and the stage it is in now.
  run: Omit<LoopRun, "events" | "total"> & { events: LoopEvent[]; stage: LoopStage | null; startedAt: number | null };
  start(kind: "discover" | "cycle", issue?: string): void;
}

const message = (failure: unknown) => (failure instanceof Error ? failure.message : String(failure));
const IDLE = { kind: null, issue: null, events: [], running: false, error: null, stage: null, startedAt: null } satisfies HarnessState["run"];

export function useHarness(): HarnessState {
  const [harness, setHarness] = useState<HarnessView | null>(null);
  const [harnessError, setHarnessError] = useState<string | null>(null);
  const [loop, setLoop] = useState<LoopState | null>(null);
  const [loopError, setLoopError] = useState<string | null>(null);
  const [run, setRun] = useState<HarnessState["run"]>(IDLE);
  const seen = useRef(0);
  const following = useRef(false);

  const refreshLoop = useCallback(
    () =>
      fetchLoop().then(
        (next) => (setLoop(next), setLoopError(null)),
        (failure) => setLoopError(message(failure)),
      ),
    [],
  );

  // Reads the run's new lines every second until it ends. The stored issues are read again as it
  // goes, since each step saves where its issue now stands.
  const follow = useCallback(() => {
    if (following.current) return;
    following.current = true;
    let ticks = 0;
    const tick = async () => {
      try {
        const next = await fetchRun(seen.current);
        seen.current = next.total;
        setRun((was) => {
          const events = [...was.events, ...next.events];
          return { ...next, events, stage: events.at(-1)?.stage ?? was.stage, startedAt: was.startedAt ?? (next.running ? Date.now() : null) };
        });
        if (++ticks % 3 === 0 || !next.running) void refreshLoop();
        if (next.running) return void setTimeout(tick, 1000);
      } catch (failure) {
        setRun((was) => ({ ...was, running: false, error: message(failure) }));
      }
      following.current = false;
    };
    void tick();
  }, [refreshLoop]);

  useEffect(() => {
    // The agent server can take a few seconds to start: keep asking until it answers.
    let retry: ReturnType<typeof setTimeout> | undefined;
    const load = () =>
      fetchHarness().then(
        (next) => (setHarness(next), setHarnessError(null)),
        (failure) => {
          setHarnessError(message(failure));
          retry = setTimeout(load, 2000);
        },
      );
    void load();
    void refreshLoop();
    // A run started before this page opened, or before a reload, is picked back up.
    follow();
    return () => clearTimeout(retry);
  }, [refreshLoop, follow]);

  const start = useCallback(
    (kind: "discover" | "cycle", issue?: string) => {
      if (run.running) return;
      seen.current = 0;
      setRun({ ...IDLE, kind, issue: issue ?? null, running: true, stage: kind === "discover" ? "discover" : "reproduce", startedAt: Date.now() });
      startRun(kind, issue).then(follow, (failure) => setRun((was) => ({ ...was, running: false, error: message(failure) })));
    },
    [run.running, follow],
  );

  return { harness, harnessError, loop, loopError, run, start };
}
