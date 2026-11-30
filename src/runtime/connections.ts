import { useCallback, useEffect, useState } from "react";
import { accountConnectUrl, connectionsEnabled, connectLinkedin as startLinkedin, fetchConnections, openBrowser as startBrowser } from "../service";
import type { Connections, LinkedAccount } from "../service";

const ACCOUNTS: { key: LinkedAccount; label: string }[] = [
  { key: "gmail", label: "Gmail" },
  { key: "drive", label: "Drive" },
  { key: "calendar", label: "Calendar" },
  { key: "granola", label: "Granola" },
];

export interface AccountState {
  key: LinkedAccount;
  label: string;
  state: "hidden" | "disconnected" | "connected";
  connect(): void;
}

export interface ConnectionsState {
  accounts: AccountState[];
  linkedin: "hidden" | "disconnected" | "connecting" | "connected";
  connectLinkedin(): void;
  // "open" while the agent's browser window is showing for the person to sign in to sites.
  browser: "hidden" | "closed" | "open";
  openBrowser(): void;
  error: string | null;
}

const message = (failure: unknown) => (failure instanceof Error ? failure.message : String(failure));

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

  const connectAccount = useCallback((account: LinkedAccount) => {
    setError(null);
    accountConnectUrl(account).then(
      (url) => window.open(url, "_blank", "noopener"),
      (failure: unknown) => setError(message(failure)),
    );
  }, []);

  const connectLinkedin = useCallback(() => {
    setError(null);
    startLinkedin().then(
      () => setConnections((current) => (current ? { ...current, linkedin: { ...current.linkedin, connecting: true, error: null } } : current)),
      (failure: unknown) => setError(message(failure)),
    );
  }, []);

  const openBrowser = useCallback(() => {
    setError(null);
    startBrowser().then(
      () => setConnections((current) => (current ? { ...current, browser: { ...current.browser, connecting: true, error: null } } : current)),
      (failure: unknown) => setError(message(failure)),
    );
  }, []);

  // A sign-in window is open on the agent's machine. Ask until it has closed.
  const waiting = (connections?.linkedin.connecting ?? false) || (connections?.browser?.connecting ?? false);
  useEffect(() => {
    if (!waiting) return;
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
  }, [waiting]);

  const accounts = ACCOUNTS.map(({ key, label }): AccountState => {
    const account = connections?.[key];
    return {
      key,
      label,
      state: !account?.available ? "hidden" : account.connected ? "connected" : "disconnected",
      connect: () => connectAccount(key),
    };
  });
  const linkedin = connections?.linkedin;
  const linkedinState = !linkedin?.available
    ? "hidden"
    : linkedin.connecting
      ? "connecting"
      : linkedin.connected
        ? "connected"
        : "disconnected";
  const browser = connections?.browser;
  const browserState = !browser?.available ? "hidden" : browser.connecting ? "open" : "closed";
  return {
    accounts,
    linkedin: linkedinState,
    connectLinkedin,
    browser: browserState,
    openBrowser,
    error: error ?? linkedin?.error ?? browser?.error ?? null,
  };
}
