// The vault on screen: the form the agent's request opens, the line it leaves behind, and the list.
import { useEffect, useId, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { AnimatePresence, motion } from "motion/react";
import { Eye, EyeOff, Lock, Plus, X } from "lucide-react";
import { addSecret, saveSecret } from "../runtime";
import type { Decision, SecretEntry, SpottedSecret, ToolCall, VaultState } from "../runtime";
import { ActivityRow, stroke } from "./parts";
import type { ActivityStatus } from "./parts";
import { collapse } from "./studio-motion";

const KINDS: Record<string, string> = { password: "Password", api_key: "API key", other: "Secret" };
const kindName = (kind: string) => KINDS[kind] ?? KINDS.other;
const message = (failure: unknown) => (failure instanceof Error ? failure.message : String(failure));

export function Field({ label, children }: { label: string; children: (id: string) => ReactNode }) {
  const id = useId();
  return (
    <div className="s-field">
      <label htmlFor={id}>{label}</label>
      {children(id)}
    </div>
  );
}

// Hidden as it is typed, with a way to check it. Never offered to the browser's own password store.
function SecretInput(props: { id: string; value: string; onChange: (value: string) => void; autoFocus?: boolean; shown?: boolean }) {
  const [shown, setShown] = useState(props.shown ?? false);
  return (
    <div className="input">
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
      <button type="button" className="icon-btn small" onClick={() => setShown(!shown)} aria-pressed={shown} aria-label={shown ? "Hide" : "Show"}>
        {shown ? <EyeOff size={14} strokeWidth={stroke} /> : <Eye size={14} strokeWidth={stroke} />}
      </button>
    </div>
  );
}

function Head({ title, children }: { title: ReactNode; children: ReactNode }) {
  return (
    <div className="card-head">
      <span className="card-icon">
        <Lock size={15} strokeWidth={stroke} />
      </span>
      <span className="stack">
        <strong>{title}</strong>
        <span className="muted">{children}</span>
      </span>
    </div>
  );
}

export function Failure({ error }: { error: string | null }) {
  return error ? (
    <p className="form-error" role="alert">
      {error}
    </p>
  ) : null;
}

// A popup over the whole page. Drawn at the top of the app, outside the moving chat list. Escape closes it.
export function Popup({ label, onClose, children }: { label: string; onClose: () => void; children: ReactNode }) {
  useEffect(() => {
    const onKey = (event: globalThis.KeyboardEvent) => event.key === "Escape" && onClose();
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <motion.div className="popup-backdrop" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.18 }}>
      <motion.div
        className="popup"
        role="dialog"
        aria-modal="true"
        aria-label={label}
        initial={{ opacity: 0, y: 14, scale: 0.97 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        exit={{ opacity: 0, y: 8, scale: 0.98 }}
        transition={{ type: "spring", stiffness: 420, damping: 34 }}
      >
        <button type="button" className="icon-btn small popup-close" onClick={onClose} aria-label="Close">
          <X size={15} strokeWidth={stroke} />
        </button>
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
    <form className="form" onSubmit={save} autoComplete="off">
      <Head title={secret.label}>
        Used only on <b>{secret.domain}</b>. Charm never sees what you type.
      </Head>
      {secret.kind === "password" && (
        <Field label="Username or email (optional)">
          {(id) => (
            <input
              id={id}
              className="text-input"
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
      <Failure error={error} />
      <div className="card-actions">
        <button type="submit" className="btn primary" disabled={!value || saving}>
          {saving ? "Saving…" : "Save to vault"}
        </button>
        <button type="button" className="btn" onClick={() => onDecide("reject")} disabled={saving}>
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
    <form className="form" onSubmit={save} autoComplete="off">
      <Head title={`That looks like ${spotted.kind === "password" ? "a password" : "an API key"}`}>
        Save it to your vault instead of sending it in chat. Charm can use it, but never sees it. The rest of that line
        stays out of the chat too.
      </Head>
      <Field label="Name">
        {(id) => (
          <input
            id={id}
            className="text-input"
            type="text"
            value={label}
            onChange={(e) => setLabel(e.target.value)}
            placeholder="GitHub login"
            autoFocus={!spotted.label}
          />
        )}
      </Field>
      <Field label="Site it is for">
        {(id) => (
          <input
            id={id}
            className="text-input"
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
              className="text-input"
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
      <Failure error={error} />
      <div className="card-actions">
        <button type="submit" className="btn primary" disabled={!ready || saving}>
          {saving ? "Saving…" : "Save and send"}
        </button>
        <button type="button" className="btn" onClick={props.onBack} disabled={saving}>
          Back to message
        </button>
      </div>
      <button type="button" className="link-btn plain" onClick={props.onNotSecret} disabled={saving}>
        Not a secret? Send the message as written
      </button>
    </form>
  );
}

// What a secret request leaves in the conversation. A waiting one opens again; a declined one can still be filled in.
export function SecretLine({ tool, onReopen }: { tool: ToolCall; onReopen: () => void }) {
  const secret = tool.secret!;
  const waiting = tool.status === "pending-approval";
  const declined = tool.status === "rejected";
  const failed = tool.output?.startsWith("Not saved");
  const state = waiting ? "Waiting for you" : declined ? "Declined" : failed ? "Not saved" : tool.output ? "Saved to vault" : "Saving";
  const status: ActivityStatus = waiting ? "waiting" : declined || failed ? "failed" : tool.output ? "done" : "running";

  return (
    <ActivityRow
      icon="lock"
      title={`${secret.label} · ${secret.domain}`}
      status={status}
      note={state}
      action={
        (declined || waiting) && (
          <button type="button" className="pill-btn" onClick={onReopen}>
            {waiting ? "Open" : "Enter it now"}
          </button>
        )
      }
    />
  );
}

function Entry({ entry, onRemove }: { entry: SecretEntry; onRemove: () => Promise<void> }) {
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  return (
    <motion.li layout initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0, height: 0 }} transition={{ duration: 0.18 }}>
      <span className="pop-item-label">
        <Lock size={13} strokeWidth={stroke} className="muted" />
        <span className="stack">
          <span className="ellipsis">{entry.label}</span>
          <span className="muted small ellipsis">{[entry.domain, entry.username].filter(Boolean).join(" · ")}</span>
          {error && <span className="form-error">{error}</span>}
        </span>
      </span>
      {asking ? (
        <span className="confirm">
          <button type="button" className="link-btn danger" onClick={() => onRemove().catch((failure: unknown) => setError(message(failure)))}>
            Remove
          </button>
          <button type="button" className="link-btn" onClick={() => setAsking(false)}>
            Keep
          </button>
        </span>
      ) : (
        <button type="button" className="link-btn" onClick={() => setAsking(true)} aria-label={`Remove ${entry.label}`}>
          Remove
        </button>
      )}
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
    <motion.form className="form vault-add" onSubmit={save} autoComplete="off" {...collapse}>
      <Field label="Name">
        {(id) => <input id={id} className="text-input" type="text" value={label} onChange={(e) => setLabel(e.target.value)} placeholder="GitHub login" autoFocus />}
      </Field>
      <Field label="Site it is for">
        {(id) => (
          <input
            id={id}
            className="text-input"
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
          <select id={id} className="text-input" value={kind} onChange={(e) => setKind(e.target.value)}>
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
            <input
              id={id}
              className="text-input"
              type="text"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              autoComplete="off"
              autoCapitalize="off"
              spellCheck={false}
            />
          )}
        </Field>
      )}
      <Field label={kindName(kind)}>{(id) => <SecretInput id={id} value={value} onChange={setValue} />}</Field>
      <Failure error={error} />
      <div className="card-actions">
        <button type="submit" className="btn primary small" disabled={!ready || saving}>
          {saving ? "Saving…" : "Save to vault"}
        </button>
        <button type="button" className="btn small" onClick={onDone} disabled={saving}>
          Cancel
        </button>
      </div>
    </motion.form>
  );
}

// The vault list, drawn inside the top bar's Vault popover.
export function VaultContent({ vault }: { vault: VaultState }) {
  const [adding, setAdding] = useState(false);
  return (
    <>
      <div className="pop-head">
        <strong>Vault</strong>
        <span>Each one works only on its own site. Charm never sees them.</span>
      </div>
      <AnimatePresence initial={false}>{adding && <AddForm key="add" vault={vault} onDone={() => setAdding(false)} />}</AnimatePresence>
      {vault.entries.length === 0 && !adding && <p className="pop-empty">Nothing saved yet. Charm asks here when a task needs a password or key.</p>}
      <ul className="pop-list">
        <AnimatePresence initial={false}>
          {vault.entries.map((entry) => (
            <Entry key={entry.id} entry={entry} onRemove={() => vault.remove(entry.id)} />
          ))}
        </AnimatePresence>
      </ul>
      {!adding && (
        <button className="pop-foot" onClick={() => setAdding(true)}>
          <Plus size={14} strokeWidth={stroke} /> Add a password or key
        </button>
      )}
    </>
  );
}
