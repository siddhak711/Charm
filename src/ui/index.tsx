// Layer 7: ui. What is drawn on screen. Imports: runtime.
import { useEffect, useRef, useState } from "react";
import type { FormEvent, KeyboardEvent } from "react";
import { AnimatePresence, motion } from "motion/react";
import { hasCardNumber, providerLabel, spotSecret, useChat, useConnections, useVault, withoutSecret } from "../runtime";
import type { Decision, Message, SpottedSecret, ToolCall } from "../runtime";
import { Markdown } from "./markdown";
import { Popup, SecretForm, SecretLine, SpottedForm, VaultButton, VaultPanel } from "./vault";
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

function Tool({ tool, onDecide, onReopen }: { tool: ToolCall; onDecide: (decision: Decision) => void; onReopen: () => void }) {
  const [open, setOpen] = useState(false);
  if (tool.secret) return <SecretLine tool={tool} onReopen={onReopen} />;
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

function Bubble(props: { message: Message; onDecide: (toolId: string, decision: Decision) => void; onReopen: (toolId: string) => void }) {
  const { message, onDecide, onReopen } = props;
  const thinking = message.pending && !message.text && message.tools.length === 0;
  return (
    <motion.li className={`row ${message.role}`} layout="position" {...enter}>
      <div className="bubble">
        {message.tools.map((tool) => (
          <Tool
            key={tool.id}
            tool={tool}
            onDecide={(decision) => onDecide(tool.id, decision)}
            onReopen={() => onReopen(tool.id)}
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
  const [spotted, setSpotted] = useState<SpottedSecret | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  // The secret request shown as a popup: the one the agent is waiting on, unless the user set it aside,
  // or a declined one the user chose to fill in after all.
  const [hidden, setHidden] = useState<string | null>(null);
  const [reopened, setReopened] = useState<string | null>(null);
  const end = useRef<HTMLDivElement>(null);
  const tools = chat.messages.flatMap((message) => message.tools);
  const waiting = tools.find((tool) => tool.secret && tool.status === "pending-approval");
  const asking = waiting && waiting.id !== hidden ? waiting : tools.find((tool) => tool.secret && tool.id === reopened && tool.status === "rejected");

  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [chat.messages]);

  const submit = (event?: FormEvent) => {
    event?.preventDefault();
    if (chat.busy || chat.awaitingApproval || spotted || !draft.trim()) return;
    setNotice(null);
    if (hasCardNumber(draft)) {
      setNotice("That looks like a card number. Charm does not take card numbers, so the message was not sent.");
      return;
    }
    const found = spotSecret(draft);
    if (found) return setSpotted(found);
    chat.send(draft);
    setDraft("");
  };

  // The message box is locked while a caught secret is held, so the message sent is the one that was checked.
  const sendSaved = (label: string, value: string) => {
    if (!spotted) return;
    chat.send(withoutSecret(draft, spotted, value, label));
    setDraft("");
    setSpotted(null);
  };

  // The user says it was not a secret after all. Their call: the message goes out as written.
  const sendAsWritten = () => {
    chat.send(draft);
    setDraft("");
    setSpotted(null);
  };

  const answer = (tool: ToolCall, decision: Decision) => {
    if (tool.status === "pending-approval") return chat.decide(tool.id, decision);
    setReopened(null);
    if (decision === "approve") chat.secretSaved(tool.id, tool.secret?.label ?? tool.name);
  };

  const reopen = (toolId: string) => (waiting?.id === toolId ? setHidden(null) : setReopened(toolId));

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
            <Bubble key={message.id} message={message} onDecide={chat.decide} onReopen={reopen} />
          ))}
        </AnimatePresence>
        <div ref={end} />
      </ul>

      {notice && (
        <p className="note error-note composer-note" role="alert">
          {notice}
        </p>
      )}
      <AnimatePresence>
        {asking && (
          <Popup key={asking.id} label={asking.secret!.label} onClose={() => (asking === waiting ? setHidden(asking.id) : setReopened(null))}>
            <SecretForm tool={asking} onDecide={(decision) => answer(asking, decision)} />
          </Popup>
        )}
        {spotted && !asking && (
          <Popup key="spotted" label="Save to the vault" onClose={() => setSpotted(null)}>
            <SpottedForm spotted={spotted} onSaved={sendSaved} onBack={() => setSpotted(null)} onNotSecret={sendAsWritten} />
          </Popup>
        )}
      </AnimatePresence>
      <form className="composer" onSubmit={submit}>
        <textarea
          value={draft}
          onChange={(event) => {
            setDraft(event.target.value);
            setNotice(null);
          }}
          onKeyDown={onKey}
          placeholder={chat.awaitingApproval ? "Answer the request above" : "Message the agent"}
          disabled={chat.awaitingApproval || !!spotted}
          readOnly={!!spotted}
          rows={1}
          autoFocus
        />
        {chat.busy ? (
          <button type="button" onClick={chat.stop}>
            Stop
          </button>
        ) : (
          <button type="submit" disabled={!draft.trim() || chat.awaitingApproval || !!spotted}>
            Send
          </button>
        )}
      </form>
    </main>
  );
}
