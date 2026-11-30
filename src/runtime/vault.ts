import { useCallback, useEffect, useState } from "react";
import { addSecret as sendNewSecret, connectionsEnabled, deleteSecret, fetchSecrets, saveSecret as sendSecret } from "../service";
import type { NewSecret, SecretEntry } from "../service";

export interface VaultState {
  enabled: boolean;
  entries: SecretEntry[];
  open: boolean;
  toggle(): void;
  close(): void;
  // Both reject with a message fit to show when the save or removal fails.
  add(secret: NewSecret): Promise<void>;
  remove(id: string): Promise<void>;
}

// A form in the chat saves outside the vault list, so the list listens for it.
const listeners = new Set<() => void>();

export async function saveSecret(token: string, username: string, value: string): Promise<void> {
  await sendSecret(token, username, value);
  for (const refresh of listeners) refresh();
}

export async function addSecret(secret: NewSecret): Promise<void> {
  await sendNewSecret(secret);
  for (const refresh of listeners) refresh();
}

export function useVault(): VaultState {
  const enabled = connectionsEnabled();
  const [entries, setEntries] = useState<SecretEntry[]>([]);
  const [open, setOpen] = useState(false);

  const refresh = useCallback(() => {
    if (!enabled) return;
    // A failed refresh keeps the last list. The next one will catch up.
    fetchSecrets().then(setEntries, () => undefined);
  }, [enabled]);

  useEffect(() => {
    refresh();
    listeners.add(refresh);
    window.addEventListener("focus", refresh);
    return () => {
      listeners.delete(refresh);
      window.removeEventListener("focus", refresh);
    };
  }, [refresh]);

  const toggle = useCallback(() => {
    setOpen((current) => !current);
    refresh();
  }, [refresh]);
  const close = useCallback(() => setOpen(false), []);

  const add = addSecret;

  const remove = useCallback(async (id: string) => {
    await deleteSecret(id);
    setEntries((current) => current.filter((entry) => entry.id !== id));
  }, []);

  return { enabled, entries, open, toggle, close, add, remove };
}
