// Layer 7: ui. What is drawn on screen. Imports: runtime.
import { useEffect, useRef, useState } from "react";
import type { FormEvent, KeyboardEvent } from "react";
import { AnimatePresence, motion } from "motion/react";
import { providerLabel, saveSecret, useChat, useConnections, useVault } from "../runtime";
import type { Decision, Message, SecretRequest, ToolCall } from "../runtime";
import { Markdown } from "./markdown";
import "./styles.css";

const enter = {
  initial: { opacity: 0, y: 10 },
  animate: { opacity: 1, y: 0 },
  exit: { opacity: 0 },
  transition: { duration: 0.22, ease: "easeOut" as const },
};

function Approval({ tool, onDecide }: { tool: ToolCall; onDecide: (decision: Decision) => void }) {
  return (
    <motion.div className="tool approval" layout {...enter}>
      <div className="tool-head">
        <span className="tool-name">{tool.name}</span>
      </div>
      <pre className="tool-body open">{tool.input}</pre>
      <div className="approval-actions">
        <button type="button" onClick={() => onDecide("approve")}>
          Approve
        </button>
        <button type="button" className="secondary" onClick={() => onDecide("reject")}>
          Reject
        </button>
      </div>
    </motion.div>
  );
}

// The value lives in this form only until it is sent to the vault. It never joins the conversation.
function SecretForm({ secret, onDecide }: { secret: SecretRequest; onDecide: (decision: Decision) => void }) {
  const [username, setUsername] = useState("");
  const [value, setValue] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const save = (event: FormEvent) => {
    event.preventDefault();
    if (!value || saving) return;
    setSaving(true);
    setError(null);
    saveSecret(secret.token, username, value).then(
      () => {
        setValue("");
        onDecide("approve");
      },
      (failure: unknown) => {
        setSaving(false);
        setError(failure instanceof Error ? failure.message : String(failure));
      },
    );
  };

  return (
    <motion.form className="tool approval secret" layout {...enter} onSubmit={save} autoComplete="off">
      <div className="secret-head">
        <strong>Save to vault: {secret.label}</strong>
        <span>
          Charm will use this on <b>{secret.domain}</b> only. The agent never sees what you type.
        </span>
      </div>
      {secret.kind === "password" && (
        <input
          type="text"
          placeholder="Username or email (optional)"
          value={username}
          onChange={(event) => setUsername(event.target.value)}
          autoComplete="off"
        />
      )}
      <input
        type="password"
        placeholder={secret.kind === "api_key" ? "API key" : secret.kind === "password" ? "Password" : "Secret"}
        value={value}
        onChange={(event) => setValue(event.target.value)}
        autoComplete="new-password"
        autoFocus
      />
      {error && <p className="note error-note">{error}</p>}
      <div className="approval-actions">
        <button type="submit" disabled={!value || saving}>
          Save to vault
        </button>
        <button type="button" className="secondary" onClick={() => onDecide("reject")} disabled={saving}>
          Decline
        </button>
      </div>
    </motion.form>
  );
}

function Tool({ tool, onDecide }: { tool: ToolCall; onDecide: (decision: Decision) => void }) {
  const [open, setOpen] = useState(false);
  if (tool.status === "pending-approval" && tool.secret) return <SecretForm secret={tool.secret} onDecide={onDecide} />;
  if (tool.status === "pending-approval") return <Approval tool={tool} onDecide={onDecide} />;
  return (
    <motion.div className="tool" layout {...enter}>
      <button type="button" className="tool-head" onClick={() => setOpen(!open)} aria-expanded={open}>
        <span className="tool-name">{tool.name}</span>
        <span className="tool-toggle">
          {tool.status === "approved" && "Approved · "}
          {tool.status === "rejected" && "Rejected · "}
          {open ? "Hide" : "Show"}
        </span>
      </button>
      <AnimatePresence initial={false}>
        {open && (
          <motion.pre
            className="tool-body"
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: "auto", opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.2 }}
          >
            {`input: ${tool.input}\noutput: ${tool.output ?? "running"}`}
          </motion.pre>
        )}
      </AnimatePresence>
    </motion.div>
  );
}

function Bubble({ message, onDecide }: { message: Message; onDecide: (toolId: string, decision: Decision) => void }) {
  const thinking = message.pending && !message.text && message.tools.length === 0;
  return (
    <motion.li className={`row ${message.role}`} layout="position" {...enter}>
      <div className="bubble">
        {message.tools.map((tool) => (
          <Tool key={tool.id} tool={tool} onDecide={(decision) => onDecide(tool.id, decision)} />
        ))}
        {thinking && (
          <span className="dots" aria-label="Thinking">
            <i />
            <i />
            <i />
          </span>
        )}
        {message.text && (
          message.role === "assistant" ? (
            <div className={message.pending ? "md pending" : "md"}>
              <Markdown text={message.text} />
              {message.pending && <span className="caret" />}
            </div>
          ) : (
            <p className="text">{message.text}</p>
          )
        )}
      </div>
    </motion.li>
  );
}

export function App() {
  const chat = useChat();
  const connections = useConnections();
  const vault = useVault();
  const [draft, setDraft] = useState("");
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [chat.messages]);

  const submit = (event?: FormEvent) => {
    event?.preventDefault();
    if (chat.busy || chat.awaitingApproval || !draft.trim()) return;
    chat.send(draft);
    setDraft("");
  };

  const onKey = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      submit();
    }
  };

  return (
    <main className="app">
      <header className="bar">
        <h1>
          Charm <span className="label">{providerLabel()}</span>
        </h1>
        <div className="bar-actions">
          {connections.gmail === "disconnected" && (
            <button type="button" className="ghost" onClick={connections.connectGmail}>
              Connect Gmail
            </button>
          )}
          {connections.gmail === "connected" && <span className="note">Gmail connected</span>}
          {connections.linkedin === "disconnected" && (
            <button type="button" className="ghost" onClick={connections.connectLinkedin}>
              Connect LinkedIn
            </button>
          )}
          {connections.linkedin === "connecting" && (
            <span className="note">Signing in to LinkedIn: finish in the browser window that opened</span>
          )}
          {connections.linkedin === "connected" && <span className="note">LinkedIn connected</span>}
          {vault.enabled && (
            <button type="button" className="ghost" onClick={vault.toggle} aria-expanded={vault.entries !== null}>
              Vault
            </button>
          )}
          <button type="button" className="ghost" onClick={chat.reset} disabled={chat.messages.length === 0}>
            Clear
          </button>
        </div>
      </header>
      {connections.error && <p className="note error-note">{connections.error}</p>}
      {vault.error && <p className="note error-note">{vault.error}</p>}
      {vault.entries && (
        <ul className="vault">
          {vault.entries.length === 0 && <li className="note">Nothing saved. The agent asks when a task needs a password or key.</li>}
          {vault.entries.map((entry) => (
            <li key={entry.id}>
              <span>
                {entry.label} <span className="note">{[entry.domain, entry.username].filter(Boolean).join(" · ")}</span>
              </span>
              <button type="button" className="ghost" onClick={() => vault.remove(entry.id)}>
                Remove
              </button>
            </li>
          ))}
        </ul>
      )}

      <ul className="list">
        {chat.messages.length === 0 && <li className="empty">Send a message to start.</li>}
        <AnimatePresence initial={false}>
          {chat.messages.map((message) => (
            <Bubble key={message.id} message={message} onDecide={chat.decide} />
          ))}
        </AnimatePresence>
        <div ref={end} />
      </ul>

      <form className="composer" onSubmit={submit}>
        <textarea
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={onKey}
          placeholder={chat.awaitingApproval ? "Answer the request above" : "Message the agent"}
          disabled={chat.awaitingApproval}
          rows={1}
          autoFocus
        />
        {chat.busy ? (
          <button type="button" onClick={chat.stop}>
            Stop
          </button>
        ) : (
          <button type="submit" disabled={!draft.trim() || chat.awaitingApproval}>
            Send
          </button>
        )}
      </form>
    </main>
  );
}
