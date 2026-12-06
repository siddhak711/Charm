import { useCallback, useEffect, useState } from "react";
import { connectionsEnabled, fetchPreferences, savePreferences } from "../service";

export interface BypassState {
  // null until the agent server has answered, and always for the demo and direct-model providers.
  on: boolean | null;
  toggle(): void;
  error: string | null;
}

export function useBypass(): BypassState {
  const [on, setOn] = useState<boolean | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!connectionsEnabled()) return;
    let current = true;
    const refresh = () =>
      void fetchPreferences().then((next) => {
        if (current && next) setOn(next.bypass);
      });
    refresh();
    window.addEventListener("focus", refresh);
    return () => {
      current = false;
      window.removeEventListener("focus", refresh);
    };
  }, []);

  const toggle = useCallback(() => {
    if (on === null) return;
    setError(null);
    savePreferences({ bypass: !on }).then(
      (saved) => setOn(saved.bypass),
      (failure: unknown) => setError(failure instanceof Error ? failure.message : String(failure)),
    );
  }, [on]);

  return { on, toggle, error };
}
