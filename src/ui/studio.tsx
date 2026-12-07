// The design preview (?preview): every state of the chat, drawn from made-up content.
// Nothing here reaches the agent. Press "?" to flip between states.
import { useEffect, useRef, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { AnimatePresence, LayoutGroup, MotionConfig, motion } from "motion/react";
import { Check, Eye, EyeOff, KeyRound, Lock, Mail, Monitor, Moon, Plug, Plus, Sun, X } from "lucide-react";
import { Markdown } from "./markdown";
import { ActivityRow, Composer, Hero, Mark, Popover, SUGGESTIONS, stroke } from "./parts";
import { CONNECTIONS, STATES, STREAM_TEXT, VAULT, turnsFor } from "./studio-data";
import type { DesignState, EmailApproval, SecretAsk, Turn } from "./studio-data";
import { pop, rise, spring } from "./studio-motion";

type Theme = "system" | "dark" | "light";

function TopBar({ scrolled }: { scrolled: boolean }) {
  const connected = CONNECTIONS.filter((c) => c.connected).length;
  return (
    <header className={scrolled ? "topbar scrolled" : "topbar"}>
      <div className="brand">
        <Mark />
        <span className="name">Charm</span>
        <span className="status" role="status" aria-label="Online" title="Online">
          <i className="dot" />
        </span>
      </div>
      <div className="top-actions">
        <Popover label="Connections" icon={<Plug size={15} strokeWidth={stroke} />} meta={`${connected}`}>
          <div className="pop-head">
            <strong>Connections</strong>
            <span>
              {connected} of {CONNECTIONS.length} connected
            </span>
          </div>
          <ul className="pop-list">
            {CONNECTIONS.map((c) => (
              <li key={c.key}>
                <span className="pop-item-label">
                  <i className={c.connected ? "dot" : "dot off"} />
                  {c.label}
                </span>
                {c.connected ? <span className="muted">Connected</span> : <button className="pill-btn">Connect</button>}
              </li>
            ))}
          </ul>
        </Popover>
        <Popover label="Vault" icon={<KeyRound size={15} strokeWidth={stroke} />} meta={`${VAULT.length}`}>
          <div className="pop-head">
            <strong>Vault</strong>
            <span>Saved privately. Never shown to the agent.</span>
          </div>
          <ul className="pop-list">
            {VAULT.map((v) => (
              <li key={v.id}>
                <span className="pop-item-label">
                  <Lock size={13} strokeWidth={stroke} className="muted" />
                  <span className="stack">
                    <span>{v.label}</span>
                    <span className="muted small">{v.site}</span>
                  </span>
                </span>
                <button className="link-btn">Remove</button>
              </li>
            ))}
          </ul>
          <button className="pop-foot">
            <Plus size={14} strokeWidth={stroke} /> Add a password or key
          </button>
        </Popover>
      </div>
    </header>
  );
}

function ApprovalCard({ approval }: { approval: EmailApproval }) {
  const [decision, setDecision] = useState<"sent" | "declined" | null>(null);
  return (
    <motion.div className="card" layout {...rise}>
      <div className="card-head">
        <span className="card-icon">
          <Mail size={15} strokeWidth={stroke} />
        </span>
        <strong>{approval.question}</strong>
      </div>
      <dl className="email">
        <div>
          <dt>To</dt>
          <dd>{approval.to}</dd>
        </div>
        <div>
          <dt>Subject</dt>
          <dd>{approval.subject}</dd>
        </div>
      </dl>
      <p className="email-body">{approval.body}</p>
      <AnimatePresence mode="wait" initial={false}>
        {decision === null ? (
          <motion.div key="ask" className="card-actions" {...rise}>
            <button className="btn primary" onClick={() => setDecision("sent")}>
              Send email
            </button>
            <button className="btn" onClick={() => setDecision("declined")}>
              Don't send
            </button>
          </motion.div>
        ) : (
          <motion.div key="done" className={`card-result ${decision}`} {...rise}>
            {decision === "sent" ? <Check size={14} strokeWidth={2} /> : <X size={14} strokeWidth={2} />}
            {decision === "sent" ? "Sent" : "Not sent"}
          </motion.div>
        )}
      </AnimatePresence>
    </motion.div>
  );
}

function SecretCard({ secret }: { secret: SecretAsk }) {
  const [value, setValue] = useState("");
  const [show, setShow] = useState(false);
  const [saved, setSaved] = useState(false);
  const save = (e: FormEvent) => {
    e.preventDefault();
    if (value) setSaved(true);
  };
  return (
    <motion.form className="card" layout {...rise} onSubmit={save}>
      <div className="card-head">
        <span className="card-icon">
          <Lock size={15} strokeWidth={stroke} />
        </span>
        <span className="stack">
          <strong>{secret.label}</strong>
          <span className="muted">{secret.reason}</span>
        </span>
      </div>
      <AnimatePresence mode="wait" initial={false}>
        {saved ? (
          <motion.div key="saved" className="card-result sent" {...rise}>
            <Check size={14} strokeWidth={2} /> Saved to your vault for {secret.site}
          </motion.div>
        ) : (
          <motion.div key="ask" className="secret-body" {...rise}>
            <div className="input">
              <input type={show ? "text" : "password"} placeholder="Password" value={value} onChange={(e) => setValue(e.target.value)} autoComplete="off" />
              <button type="button" className="icon-btn small" aria-label={show ? "Hide" : "Show"} onClick={() => setShow(!show)}>
                {show ? <EyeOff size={14} strokeWidth={stroke} /> : <Eye size={14} strokeWidth={stroke} />}
              </button>
            </div>
            <p className="hint">
              Goes straight to your vault, only usable on <b>{secret.site}</b>. The agent never sees it.
            </p>
            <div className="card-actions">
              <button className="btn primary" type="submit" disabled={!value}>
                Save
              </button>
              <button className="btn" type="button">
                Not now
              </button>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </motion.form>
  );
}

// Reveals the reply a few words at a time, the way a streamed answer arrives.
function Streaming({ text }: { text: string }) {
  const words = text.split(/(?<=\s)/);
  const [count, setCount] = useState(0);
  useEffect(() => {
    if (count >= words.length) return;
    const timer = setTimeout(() => setCount((n) => n + 2), 45);
    return () => clearTimeout(timer);
  }, [count, words.length]);
  const done = count >= words.length;
  return (
    <div className="md">
      <Markdown text={words.slice(0, count).join("")} />
      {!done && <span className="caret" />}
    </div>
  );
}

function TurnView({ turn }: { turn: Turn }) {
  if (turn.role === "user")
    return (
      <motion.li className="turn user" layout="position" {...rise}>
        <p>{turn.text}</p>
      </motion.li>
    );
  return (
    <motion.li className="turn assistant" layout="position" {...rise}>
      {turn.activities.length > 0 && (
        <div className="activities">
          {turn.activities.map((a) => (
            <ActivityRow key={a.id} icon={a.icon} title={a.title} status={a.status} detail={a.detail && <p>{a.detail}</p>} />
          ))}
        </div>
      )}
      {turn.thinking && <span className="shimmer thinking">Thinking</span>}
      {turn.streaming ? <Streaming text={turn.text} /> : turn.text && <div className="md"><Markdown text={turn.text} /></div>}
      {turn.approval && <ApprovalCard approval={turn.approval} />}
      {turn.secret && <SecretCard secret={turn.secret} />}
    </motion.li>
  );
}

// The preview keeps its own draft: nothing it sends reaches the agent.
function PreviewComposer(props: { busy: boolean; lifted?: boolean; onSend: (text: string) => void; onStop: () => void }) {
  const [draft, setDraft] = useState("");
  return (
    <Composer
      value={draft}
      onChange={setDraft}
      onSubmit={() => {
        props.onSend(draft.trim());
        setDraft("");
      }}
      onStop={props.onStop}
      busy={props.busy}
      lifted={props.lifted}
    />
  );
}

function Switcher(props: { state: DesignState; setState: (s: DesignState) => void; theme: Theme; setTheme: (t: Theme) => void }) {
  const themes: { key: Theme; icon: ReactNode }[] = [
    { key: "system", icon: <Monitor size={13} strokeWidth={stroke} /> },
    { key: "dark", icon: <Moon size={13} strokeWidth={stroke} /> },
    { key: "light", icon: <Sun size={13} strokeWidth={stroke} /> },
  ];
  return (
    <motion.div className="switcher" {...pop}>
      <span className="switcher-label">Design preview</span>
      <div className="seg">
        {STATES.map((s) => (
          <button key={s.key} className={s.key === props.state ? "on" : ""} onClick={() => props.setState(s.key)}>
            {s.key === props.state && <motion.span layoutId="seg-on" className="seg-pill" transition={spring} />}
            <span>{s.label}</span>
          </button>
        ))}
      </div>
      <div className="seg row">
        {themes.map((t) => (
          <button key={t.key} className={t.key === props.theme ? "on" : ""} onClick={() => props.setTheme(t.key)} aria-label={`${t.key} theme`}>
            {t.key === props.theme && <motion.span layoutId="theme-on" className="seg-pill" transition={spring} />}
            <span>{t.icon}</span>
          </button>
        ))}
      </div>
    </motion.div>
  );
}

export function Studio() {
  const [state, setState] = useState<DesignState>("conversation");
  const [turns, setTurns] = useState<Turn[]>(() => turnsFor("conversation"));
  const [theme, setTheme] = useState<Theme>("system");
  const [switcher, setSwitcher] = useState(false);
  const [scrolled, setScrolled] = useState(false);
  const scroller = useRef<HTMLDivElement>(null);
  const timer = useRef<number>(0);

  const pick = (next: DesignState) => {
    clearTimeout(timer.current);
    setState(next);
    setTurns(turnsFor(next));
  };

  useEffect(() => {
    const key = (e: globalThis.KeyboardEvent) => {
      const typing = e.target instanceof HTMLElement && /^(INPUT|TEXTAREA)$/.test(e.target.tagName);
      if (e.key === "?" && !typing) setSwitcher((v) => !v);
    };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, []);

  useEffect(() => {
    const el = scroller.current;
    el?.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
  }, [turns]);

  // Local only: echo the message, think for a beat, then stream a canned reply.
  const send = (text: string) => {
    const id = crypto.randomUUID();
    setState("conversation");
    setTurns((t) => [...t, { id: `u${id}`, role: "user", text }, { id: `a${id}`, role: "assistant", text: "", activities: [], thinking: true }]);
    timer.current = window.setTimeout(() => {
      setTurns((t) =>
        t.map((turn) =>
          turn.id === `a${id}` ? { ...turn, thinking: false, streaming: true, text: STREAM_TEXT } : turn,
        ),
      );
    }, 1400);
  };
  const stop = () => {
    clearTimeout(timer.current);
    setTurns((t) => t.map((turn) => (turn.role === "assistant" && (turn.thinking || turn.streaming) ? { ...turn, thinking: false, streaming: false } : turn)));
  };

  const last = turns.at(-1);
  const busy = last?.role === "assistant" && Boolean(last.thinking);
  const empty = turns.length === 0;

  return (
    <MotionConfig reducedMotion="user">
      <div className="studio" data-theme={theme}>
        <TopBar scrolled={scrolled && !empty} />
        <LayoutGroup>
          {empty ? (
            <Hero suggestions={SUGGESTIONS} onPick={send}>
              <PreviewComposer lifted busy={false} onSend={send} onStop={stop} />
            </Hero>
          ) : (
            <main className="thread-wrap">
              <div className="scroll" ref={scroller} onScroll={(e) => setScrolled(e.currentTarget.scrollTop > 4)}>
                <ul className="thread">
                  <AnimatePresence initial={false}>
                    {turns.map((turn) => (
                      <TurnView key={turn.id} turn={turn} />
                    ))}
                  </AnimatePresence>
                </ul>
              </div>
              <div className="dock">
                <PreviewComposer busy={busy} onSend={send} onStop={stop} />
                <p className="fine">Charm can act for you. It asks before anything that sends, pays, or deletes.</p>
              </div>
            </main>
          )}
        </LayoutGroup>
        <AnimatePresence>{switcher && <Switcher state={state} setState={pick} theme={theme} setTheme={setTheme} />}</AnimatePresence>
        {!switcher && (
          <button className="hint-key" onClick={() => setSwitcher(true)} aria-label="Show design preview controls">
            ?
          </button>
        )}
      </div>
    </MotionConfig>
  );
}
