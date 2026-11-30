import { useCallback, useState } from "react";
import { connectionsEnabled, deleteSecret, fetchSecrets } from "../service";
import type { SecretEntry } from "../service";

export interface VaultState {
  enabled: boolean;
  // null until the list is opened.
  entries: SecretEntry[] | null;
  error: string | null;
  toggle(): void;
  remove(id: string): void;
}

export function useVault(): VaultState {
  const [entries, setEntries] = useState<SecretEntry[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const fail = (failure: unknown) => setError(failure instanceof Error ? failure.message : String(failure));

  const toggle = useCallback(() => {
    setError(null);
    if (entries) return setEntries(null);
    fetchSecrets().then(setEntries, fail);
  }, [entries]);

  const remove = useCallback((id: string) => {
    setError(null);
    deleteSecret(id).then(() => setEntries((current) => current?.filter((entry) => entry.id !== id) ?? null), fail);
  }, []);

  return { enabled: connectionsEnabled(), entries, error, toggle, remove };
}
