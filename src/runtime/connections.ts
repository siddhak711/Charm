import { useCallback, useEffect, useState } from "react";
import { connectionsEnabled, connectLinkedin as startLinkedin, fetchConnections, gmailConnectUrl } from "../service";
import type { Connections } from "../service";

export interface ConnectionsState {
  gmail: "hidden" | "disconnected" | "connected";
  connectGmail(): void;
  linkedin: "hidden" | "disconnected" | "connecting" | "connected";
  connectLinkedin(): void;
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

  const connectLinkedin = useCallback(() => {
    setError(null);
    startLinkedin().then(
      () => setConnections((current) => (current ? { ...current, linkedin: { ...current.linkedin, connecting: true, error: null } } : current)),
      (failure: unknown) => setError(failure instanceof Error ? failure.message : String(failure)),
    );
  }, []);

  const connectingLinkedin = connections?.linkedin.connecting ?? false;
  useEffect(() => {
    if (!connectingLinkedin) return;
    let current = true;
    const timer = window.setInterval(() => {
      void fetchConnections().then((next) => {
        if (current && next) setConnections(next);
      });
    }, 2000);
    return () => {
      current = false;
      window.clearInterval(timer);
    };
  }, [connectingLinkedin]);

  const linkedinError = connections?.linkedin.error ?? null;
  const gmail = connections?.gmail;
  const linkedin = connections?.linkedin;
  const linkedinState = !linkedin?.available
    ? "hidden"
    : linkedin.connecting
      ? "connecting"
      : linkedin.connected
        ? "connected"
        : "disconnected";
  const state = !gmail?.available ? "hidden" : gmail.connected ? "connected" : "disconnected";
  return { gmail: state, connectGmail, linkedin: linkedinState, connectLinkedin, error: error ?? linkedinError };
}
