// Layer 7: ui. What is drawn on screen. Imports: runtime.
import { useEffect, useRef, useState } from "react";
import type { FormEvent, KeyboardEvent } from "react";
import { AnimatePresence, motion } from "motion/react";
import { providerLabel, useChat } from "../runtime";
import type { Message, ToolCall } from "../runtime";
import "./styles.css";

const enter = {
  initial: { opacity: 0, y: 10 },
  animate: { opacity: 1, y: 0 },
  exit: { opacity: 0 },
  transition: { duration: 0.22, ease: "easeOut" as const },
};

function Tool({ tool }: { tool: ToolCall }) {
  const [open, setOpen] = useState(false);
  return (
    <motion.div className="tool" layout {...enter}>
      <button type="button" className="tool-head" onClick={() => setOpen(!open)} aria-expanded={open}>
        <span className="tool-name">{tool.name}</span>
        <span className="tool-toggle">{open ? "Hide" : "Show"}</span>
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

function Bubble({ message }: { message: Message }) {
  const thinking = message.pending && !message.text && message.tools.length === 0;
  return (
    <motion.li className={`row ${message.role}`} layout="position" {...enter}>
      <div className="bubble">
        {message.tools.map((tool) => (
          <Tool key={tool.id} tool={tool} />
        ))}
        {thinking && (
          <span className="dots" aria-label="Thinking">
            <i />
            <i />
            <i />
          </span>
        )}
        {message.text && (
          <p className="text">
            {message.text}
            {message.pending && <span className="caret" />}
          </p>
        )}
      </div>
    </motion.li>
  );
}

export function App() {
  const chat = useChat();
  const [draft, setDraft] = useState("");
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [chat.messages]);

  const submit = (event?: FormEvent) => {
    event?.preventDefault();
    if (chat.busy || !draft.trim()) return;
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
        <button type="button" className="ghost" onClick={chat.reset} disabled={chat.messages.length === 0}>
          Clear
        </button>
      </header>

      <ul className="list">
        {chat.messages.length === 0 && <li className="empty">Send a message to start.</li>}
        <AnimatePresence initial={false}>
          {chat.messages.map((message) => (
            <Bubble key={message.id} message={message} />
          ))}
        </AnimatePresence>
        <div ref={end} />
      </ul>

      <form className="composer" onSubmit={submit}>
        <textarea
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={onKey}
          placeholder="Message the agent"
          rows={1}
          autoFocus
        />
        {chat.busy ? (
          <button type="button" onClick={chat.stop}>
            Stop
          </button>
        ) : (
          <button type="submit" disabled={!draft.trim()}>
            Send
          </button>
        )}
      </form>
    </main>
  );
}
