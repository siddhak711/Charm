import { useCallback, useEffect, useState } from "react";
import { connectionsEnabled, fetchConnections, gmailConnectUrl } from "../service";
import type { Connections } from "../service";

export interface ConnectionsState {
  gmail: "hidden" | "disconnected" | "connected";
  connectGmail(): void;
  error: string | null;
}

export function useConnections(): ConnectionsState {
  const [connections, setConnections] = useState<Connections | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!connectionsEnabled()) return;
    let current = true;
    const refresh = () =>
      void fetchConnections().then((next) => {
        if (current) setConnections(next);
      });
    refresh();
    window.addEventListener("focus", refresh);
    return () => {
      current = false;
      window.removeEventListener("focus", refresh);
    };
  }, []);

  const connectGmail = useCallback(() => {
    setError(null);
    gmailConnectUrl().then(
      (url) => window.open(url, "_blank", "noopener"),
      (failure: unknown) => setError(failure instanceof Error ? failure.message : String(failure)),
    );
  }, []);

  const gmail = connections?.gmail;
  const state = !gmail?.available ? "hidden" : gmail.connected ? "connected" : "disconnected";
  return { gmail: state, connectGmail, error };
}
