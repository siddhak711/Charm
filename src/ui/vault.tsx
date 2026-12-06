// The vault on screen: the form the agent's request opens, the line it leaves behind, and the list.
import { useEffect, useId, useRef, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { AnimatePresence, motion } from "motion/react";
import { addSecret, saveSecret } from "../runtime";
import type { Decision, SecretEntry, SpottedSecret, ToolCall, VaultState } from "../runtime";

const KINDS: Record<string, string> = { password: "Password", api_key: "API key", other: "Secret" };
const kindName = (kind: string) => KINDS[kind] ?? KINDS.other;
const message = (failure: unknown) => (failure instanceof Error ? failure.message : String(failure));

const enter = {
  initial: { opacity: 0, y: 10 },
  animate: { opacity: 1, y: 0 },
  exit: { opacity: 0 },
  transition: { duration: 0.22, ease: "easeOut" as const },
};

function Lock() {
  return (
    <svg className="lock" viewBox="0 0 16 16" width="14" height="14" aria-hidden="true">
      <rect x="3" y="7" width="10" height="7" rx="1.8" fill="currentColor" />
      <path d="M5.2 7V5a2.8 2.8 0 0 1 5.6 0v2" fill="none" stroke="currentColor" strokeWidth="1.6" />
    </svg>
  );
}

function Field({ label, children }: { label: string; children: (id: string) => ReactNode }) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {children(id)}
    </div>
  );
}

// Hidden as it is typed, with a way to check it. Never offered to the browser's own password store.
function SecretInput(props: { id: string; value: string; onChange: (value: string) => void; autoFocus?: boolean; shown?: boolean }) {
  const [shown, setShown] = useState(props.shown ?? false);
  return (
    <div className="secret-input">
      <input
        id={props.id}
        type={shown ? "text" : "password"}
        value={props.value}
        onChange={(event) => props.onChange(event.target.value)}
        autoComplete="new-password"
        autoCapitalize="off"
        autoCorrect="off"
        spellCheck={false}
        autoFocus={props.autoFocus}
      />
      <button type="button" className="ghost" onClick={() => setShown(!shown)} aria-pressed={shown}>
        {shown ? "Hide" : "Show"}
      </button>
    </div>
  );
}

// A popup over the whole page. Drawn at the top of the app, outside the moving chat list. Escape closes it.
export function Popup({ label, onClose, children }: { label: string; onClose: () => void; children: ReactNode }) {
  useEffect(() => {
    const onKey = (event: globalThis.KeyboardEvent) => event.key === "Escape" && onClose();
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <motion.div className="popup-backdrop" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.16 }}>
      <motion.div
        className="popup"
        role="dialog"
        aria-modal="true"
        aria-label={label}
        initial={{ opacity: 0, y: 12, scale: 0.98 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        exit={{ opacity: 0, y: 8, scale: 0.98 }}
        transition={{ duration: 0.2, ease: "easeOut" }}
      >
        {children}
      </motion.div>
    </motion.div>
  );
}

// The value lives in this form only until it is sent to the vault. It never joins the conversation.
// While the agent waits, the form answers its request. Opened again after a decline, it saves the
// same name and site as the user's own entry: the old request stays closed.
export function SecretForm({ tool, onDecide }: { tool: ToolCall; onDecide: (decision: Decision) => void }) {
  const secret = tool.secret!;
  const waiting = tool.status === "pending-approval";
  const [username, setUsername] = useState("");
  const [value, setValue] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const save = (event: FormEvent) => {
    event.preventDefault();
    if (!value || saving) return;
    setSaving(true);
    setError(null);
    const sent = waiting
      ? saveSecret(secret.token, username, value)
      : addSecret({ label: secret.label, kind: secret.kind, domain: secret.domain, username, value });
    sent.then(
      () => {
        setValue("");
        onDecide("approve");
      },
      (failure: unknown) => {
        setSaving(false);
        setError(message(failure));
      },
    );
  };

  return (
    <form className="secret" onSubmit={save} autoComplete="off">
      <div className="secret-head">
        <Lock />
        <div>
          <strong>{secret.label}</strong>
          <p>
            Used only on <b>{secret.domain}</b>. The agent never sees what you type.
          </p>
        </div>
      </div>
      {secret.kind === "password" && (
        <Field label="Username or email (optional)">
          {(id) => (
            <input
              id={id}
              type="text"
              value={username}
              onChange={(event) => setUsername(event.target.value)}
              autoComplete="off"
              autoCapitalize="off"
              spellCheck={false}
            />
          )}
        </Field>
      )}
      <Field label={kindName(secret.kind)}>{(id) => <SecretInput id={id} value={value} onChange={setValue} autoFocus />}</Field>
      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
      <div className="approval-actions">
        <button type="submit" disabled={!value || saving}>
          {saving ? "Saving" : "Save to vault"}
        </button>
        <button type="button" className="secondary" onClick={() => onDecide("reject")} disabled={saving}>
          {waiting ? "Decline" : "Cancel"}
        </button>
      </div>
    </form>
  );
}

// A password or key typed into a chat message, caught before it was sent. Saving puts it in the vault
// and sends the message with the value replaced by its name. Nothing is sent otherwise.
export function SpottedForm(props: {
  spotted: SpottedSecret;
  onSaved: (label: string, value: string) => void;
  onBack: () => void;
  onNotSecret: () => void;
}) {
  const { spotted } = props;
  const [label, setLabel] = useState(spotted.label);
  const [domain, setDomain] = useState(spotted.domain);
  const [username, setUsername] = useState("");
  const [value, setValue] = useState(spotted.value);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ready = label.trim() && domain.trim() && value;

  const save = (event: FormEvent) => {
    event.preventDefault();
    if (!ready || saving) return;
    setSaving(true);
    setError(null);
    addSecret({ label, kind: spotted.kind, domain, username: spotted.kind === "password" ? username : "", value }).then(
      () => props.onSaved(label.trim(), value),
      (failure: unknown) => {
        setSaving(false);
        setError(message(failure));
      },
    );
  };

  return (
    <form className="secret" onSubmit={save} autoComplete="off">
      <div className="secret-head">
        <Lock />
        <div>
          <strong>That looks like {spotted.kind === "password" ? "a password" : "an API key"}</strong>
          <p>
            Save it to the vault instead of sending it in chat. The agent can use it, but never sees it. The rest of
            that line stays out of the chat too.
          </p>
        </div>
      </div>
      <Field label="Name">
        {(id) => (
          <input id={id} type="text" value={label} onChange={(e) => setLabel(e.target.value)} placeholder="GitHub login" autoFocus={!spotted.label} />
        )}
      </Field>
      <Field label="Site it is for">
        {(id) => (
          <input
            id={id}
            type="text"
            value={domain}
            onChange={(e) => setDomain(e.target.value)}
            placeholder="github.com"
            autoCapitalize="off"
            spellCheck={false}
            autoFocus={!!spotted.label && !spotted.domain}
          />
        )}
      </Field>
      {spotted.kind === "password" && (
        <Field label="Username or email (optional)">
          {(id) => (
            <input
              id={id}
              type="text"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              autoComplete="off"
              autoCapitalize="off"
              spellCheck={false}
              autoFocus={!!spotted.label && !!spotted.domain}
            />
          )}
        </Field>
      )}
      {/* Shown in the clear: the user just typed it in plain sight, and should check what will be saved. */}
      <Field label={kindName(spotted.kind)}>{(id) => <SecretInput id={id} value={value} onChange={setValue} shown />}</Field>
      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
      <div className="approval-actions">
        <button type="submit" disabled={!ready || saving}>
          {saving ? "Saving" : "Save and send"}
        </button>
        <button type="button" className="secondary" onClick={props.onBack} disabled={saving}>
          Back to message
        </button>
      </div>
      <button type="button" className="ghost not-secret" onClick={props.onNotSecret} disabled={saving}>
        Not a secret: send the message as written
      </button>
    </form>
  );
}

// What a request leaves in the conversation. The form itself opens as a popup. A declined one can still be filled in.
export function SecretLine({ tool, onReopen }: { tool: ToolCall; onReopen: () => void }) {
  const secret = tool.secret!;
  const waiting = tool.status === "pending-approval";
  const declined = tool.status === "rejected";
  const failed = tool.output?.startsWith("Not saved");
  const state = waiting ? "Waiting for you" : declined ? "Declined" : failed ? "Not saved" : tool.output ? "Saved to vault" : "Saving";

  return (
    <motion.div className={`tool secret-line${state === "Saved to vault" ? " saved" : ""}`} layout {...enter}>
      <Lock />
      <span className="secret-line-name">{secret.label}</span>
      <span className="secret-line-site">{secret.domain}</span>
      <span className="secret-line-state">{state}</span>
      {(declined || waiting) && (
        <button type="button" className="ghost secret-line-action" onClick={onReopen}>
          {waiting ? "Open" : "Enter it now"}
        </button>
      )}
    </motion.div>
  );
}

function Entry({ entry, onRemove }: { entry: SecretEntry; onRemove: () => Promise<void> }) {
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  return (
    <motion.li layout initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0, height: 0 }} transition={{ duration: 0.18 }}>
      <div className="entry">
        <div className="entry-text">
          <span className="entry-name">{entry.label}</span>
          <span className="entry-site">{[entry.domain, entry.username].filter(Boolean).join(" · ")}</span>
          {error && <span className="form-error">{error}</span>}
        </div>
        {asking ? (
          <span className="entry-confirm">
            <button type="button" className="ghost danger" onClick={() => onRemove().catch((failure: unknown) => setError(message(failure)))}>
              Remove
            </button>
            <button type="button" className="ghost" onClick={() => setAsking(false)}>
              Keep
            </button>
          </span>
        ) : (
          <button type="button" className="ghost" onClick={() => setAsking(true)} aria-label={`Remove ${entry.label}`}>
            Remove
          </button>
        )}
      </div>
    </motion.li>
  );
}

function AddForm({ vault, onDone }: { vault: VaultState; onDone: () => void }) {
  const [label, setLabel] = useState("");
  const [domain, setDomain] = useState("");
  const [kind, setKind] = useState("password");
  const [username, setUsername] = useState("");
  const [value, setValue] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ready = label.trim() && domain.trim() && value;

  const save = (event: FormEvent) => {
    event.preventDefault();
    if (!ready || saving) return;
    setSaving(true);
    setError(null);
    vault.add({ label, kind, domain, username: kind === "password" ? username : "", value }).then(onDone, (failure: unknown) => {
      setSaving(false);
      setError(message(failure));
    });
  };

  return (
    <motion.form
      className="vault-add"
      onSubmit={save}
      autoComplete="off"
      initial={{ opacity: 0, height: 0 }}
      animate={{ opacity: 1, height: "auto" }}
      exit={{ opacity: 0, height: 0 }}
      transition={{ duration: 0.2 }}
    >
      <Field label="Name">
        {(id) => <input id={id} type="text" value={label} onChange={(e) => setLabel(e.target.value)} placeholder="GitHub login" autoFocus />}
      </Field>
      <Field label="Site it is for">
        {(id) => (
          <input
            id={id}
            type="text"
            value={domain}
            onChange={(e) => setDomain(e.target.value)}
            placeholder="github.com"
            autoCapitalize="off"
            spellCheck={false}
          />
        )}
      </Field>
      <Field label="Type">
        {(id) => (
          <select id={id} value={kind} onChange={(e) => setKind(e.target.value)}>
            {Object.entries(KINDS).map(([key, name]) => (
              <option key={key} value={key}>
                {name}
              </option>
            ))}
          </select>
        )}
      </Field>
      {kind === "password" && (
        <Field label="Username or email (optional)">
          {(id) => (
            <input id={id} type="text" value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="off" autoCapitalize="off" spellCheck={false} />
          )}
        </Field>
      )}
      <Field label={kindName(kind)}>{(id) => <SecretInput id={id} value={value} onChange={setValue} />}</Field>
      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
      <div className="approval-actions">
        <button type="submit" disabled={!ready || saving}>
          {saving ? "Saving" : "Save to vault"}
        </button>
        <button type="button" className="secondary" onClick={onDone} disabled={saving}>
          Cancel
        </button>
      </div>
    </motion.form>
  );
}

export function VaultButton({ vault }: { vault: VaultState }) {
  if (!vault.enabled) return null;
  return (
    <button type="button" className="ghost vault-button" onClick={vault.toggle} aria-expanded={vault.open} data-vault-button>
      <Lock />
      Vault
      {vault.entries.length > 0 && <span className="count">{vault.entries.length}</span>}
    </button>
  );
}

export function VaultPanel({ vault }: { vault: VaultState }) {
  const [adding, setAdding] = useState(false);
  const panel = useRef<HTMLDivElement>(null);
  const { open, close } = vault;

  useEffect(() => {
    if (!open) return setAdding(false);
    const onKey = (event: globalThis.KeyboardEvent) => event.key === "Escape" && close();
    const onPress = (event: PointerEvent) => {
      const target = event.target as Element;
      if (!panel.current?.contains(target) && !target.closest("[data-vault-button]")) close();
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", onPress);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("pointerdown", onPress);
    };
  }, [open, close]);

  return (
    <AnimatePresence>
      {open && (
        <motion.div
          ref={panel}
          className="vault-panel"
          role="dialog"
          aria-label="Vault"
          initial={{ opacity: 0, y: -6, scale: 0.98 }}
          animate={{ opacity: 1, y: 0, scale: 1 }}
          exit={{ opacity: 0, y: -6, scale: 0.98 }}
          transition={{ duration: 0.16, ease: "easeOut" }}
        >
          <div className="vault-top">
            <div>
              <strong>Vault</strong>
              <p>Each one is used only on its own site. The agent never sees them.</p>
            </div>
            {!adding && (
              <button type="button" className="add" onClick={() => setAdding(true)}>
                Add
              </button>
            )}
          </div>
          <AnimatePresence initial={false}>{adding && <AddForm key="add" vault={vault} onDone={() => setAdding(false)} />}</AnimatePresence>
          {vault.entries.length === 0 && !adding && (
            <p className="vault-empty">Nothing saved yet. The agent asks here when a task needs a password or key.</p>
          )}
          <ul className="vault-list">
            <AnimatePresence initial={false}>
              {vault.entries.map((entry) => (
                <Entry key={entry.id} entry={entry} onRemove={() => vault.remove(entry.id)} />
              ))}
            </AnimatePresence>
          </ul>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
