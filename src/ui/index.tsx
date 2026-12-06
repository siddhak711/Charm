// Layer 7: ui. What is drawn on screen. Imports: runtime.
import { useEffect, useRef, useState } from "react";
import type { FormEvent, KeyboardEvent } from "react";
import { AnimatePresence, motion } from "motion/react";
import { providerLabel, useChat, useConnections, useVault } from "../runtime";
import type { Decision, Message, ToolCall } from "../runtime";
import { Markdown } from "./markdown";
import { SecretForm, SecretLine, VaultButton, VaultPanel } from "./vault";
import "./styles.css";

export { Studio } from "./studio";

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

function Tool({ tool, onDecide, onSavedLater }: { tool: ToolCall; onDecide: (decision: Decision) => void; onSavedLater: () => void }) {
  const [open, setOpen] = useState(false);
  if (tool.secret) return tool.status === "pending-approval" ? <SecretForm tool={tool} onDecide={onDecide} /> : <SecretLine tool={tool} onSavedLater={onSavedLater} />;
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

function Bubble(props: {
  message: Message;
  onDecide: (toolId: string, decision: Decision) => void;
  onSecretSaved: (toolId: string, label: string) => void;
}) {
  const { message, onDecide, onSecretSaved } = props;
  const thinking = message.pending && !message.text && message.tools.length === 0;
  return (
    <motion.li className={`row ${message.role}`} layout="position" {...enter}>
      <div className="bubble">
        {message.tools.map((tool) => (
          <Tool
            key={tool.id}
            tool={tool}
            onDecide={(decision) => onDecide(tool.id, decision)}
            onSavedLater={() => onSecretSaved(tool.id, tool.secret?.label ?? tool.name)}
          />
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
          {connections.accounts.map((account) =>
            account.state === "disconnected" ? (
              <button key={account.key} type="button" className="ghost" onClick={account.connect}>
                Connect {account.label}
              </button>
            ) : account.state === "connected" ? (
              <span key={account.key} className="note">
                {account.label} connected
              </span>
            ) : null,
          )}
          {connections.linkedin === "disconnected" && (
            <button type="button" className="ghost" onClick={connections.connectLinkedin}>
              Connect LinkedIn
            </button>
          )}
          {connections.linkedin === "connecting" && (
            <span className="note">Signing in to LinkedIn: finish in the browser window that opened</span>
          )}
          {connections.linkedin === "connected" && <span className="note">LinkedIn connected</span>}
          {connections.browser === "closed" && (
            <button type="button" className="ghost" onClick={connections.openBrowser} title="Sign in to the websites the agent should reach">
              Open browser
            </button>
          )}
          {connections.browser === "open" && <span className="note">Sign in to sites in the browser window that opened, then close it</span>}
          <VaultButton vault={vault} />
          <button type="button" className="ghost" onClick={chat.reset} disabled={chat.messages.length === 0}>
            Clear
          </button>
        </div>
        <VaultPanel vault={vault} />
      </header>
      {connections.error && <p className="note error-note">{connections.error}</p>}
      <ul className="list">
        {chat.messages.length === 0 && <li className="empty">Send a message to start.</li>}
        <AnimatePresence initial={false}>
          {chat.messages.map((message) => (
            <Bubble key={message.id} message={message} onDecide={chat.decide} onSecretSaved={chat.secretSaved} />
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
