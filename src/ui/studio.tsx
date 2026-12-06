// The design mockup: the single persistent conversation, drawn from hardcoded data.
// Nothing here is wired to the agent yet. Press "?" to flip between design states.
import "@fontsource-variable/geist";
import "@fontsource-variable/geist-mono";
import { useEffect, useRef, useState } from "react";
import type { FormEvent, KeyboardEvent, ReactNode } from "react";
import { AnimatePresence, LayoutGroup, MotionConfig, motion } from "motion/react";
import {
  ArrowUp,
  Calendar,
  Check,
  ChevronDown,
  Eye,
  EyeOff,
  FileText,
  Globe,
  KeyRound,
  Loader,
  Lock,
  Mail,
  Monitor,
  Moon,
  Paperclip,
  Plug,
  Plus,
  Search,
  Square,
  Sun,
  X,
} from "lucide-react";
import { Markdown } from "./markdown";
import { CONNECTIONS, STATES, STREAM_TEXT, SUGGESTIONS, VAULT, turnsFor } from "./studio-data";
import type { Activity, ActivityIcon, DesignState, EmailApproval, SecretAsk, Turn } from "./studio-data";
import { collapse, ease, pop, rise, soft, spring } from "./studio-motion";
import "./studio.css";

type Theme = "system" | "dark" | "light";
const ICONS: Record<ActivityIcon, typeof Calendar> = { calendar: Calendar, search: Search, mail: Mail, globe: Globe, file: FileText };
const stroke = 1.6;

// A four-leaf clover: a lucky charm.
const LEAF = "M12 11.1C9.3 9.5 7.3 7.8 7.8 5.8C8.2 4.1 10.4 3.5 12 5.1C13.6 3.5 15.8 4.1 16.2 5.8C16.7 7.8 14.7 9.5 12 11.1Z";
function Mark() {
  return (
    <svg className="mark" viewBox="0 0 24 24" aria-hidden="true">
      <g transform="translate(0 -1.2)">
        {[45, 135, 225, 315].map((r) => (
          <path key={r} fill="currentColor" transform={`rotate(${r} 12 12)`} d={LEAF} />
        ))}
        <path d="M12 13.4C12.1 16.4 12.9 19 14.6 21" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
      </g>
    </svg>
  );
}

// A small popover anchored under its button. Closes on outside click or Escape.
function Popover(props: { label: string; icon: ReactNode; meta?: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const down = (e: MouseEvent) => !ref.current?.contains(e.target as Node) && setOpen(false);
    const key = (e: globalThis.KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", down);
    document.addEventListener("keydown", key);
    return () => {
      document.removeEventListener("mousedown", down);
      document.removeEventListener("keydown", key);
    };
  }, [open]);
  return (
    <div className="pop-anchor" ref={ref}>
      <button type="button" className="top-btn" aria-label={props.label} aria-expanded={open} onClick={() => setOpen(!open)}>
        {props.icon}
        <span className="top-btn-label">{props.label}</span>
        {props.meta && <span className="top-btn-meta">{props.meta}</span>}
      </button>
      <AnimatePresence>
        {open && (
          <motion.div className="popover" role="dialog" aria-label={props.label} {...pop} style={{ transformOrigin: "top right" }}>
            {props.children}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

function TopBar({ scrolled }: { scrolled: boolean }) {
  const connected = CONNECTIONS.filter((c) => c.connected).length;
  return (
    <header className={scrolled ? "topbar scrolled" : "topbar"}>
      <div className="brand">
        <Mark />
        <span className="name">Charm</span>
        <span className="status">
          <i className="dot" /> Online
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

function ActivityRow({ activity }: { activity: Activity }) {
  const [open, setOpen] = useState(false);
  const Icon = ICONS[activity.icon];
  const expandable = Boolean(activity.detail);
  return (
    <motion.div className={`activity ${activity.status}`} layout="position" {...rise}>
      <button type="button" className="activity-head" onClick={() => expandable && setOpen(!open)} aria-expanded={expandable ? open : undefined} disabled={!expandable}>
        <span className="activity-icon">
          {activity.status === "running" ? <Loader size={14} strokeWidth={stroke} className="spin" /> : <Icon size={14} strokeWidth={stroke} />}
        </span>
        <span className={activity.status === "running" ? "activity-title shimmer" : "activity-title"}>{activity.title}</span>
        {activity.status === "done" && <Check size={13} strokeWidth={2} className="activity-check" />}
        {expandable && (
          <motion.span className="chev" animate={{ rotate: open ? 180 : 0 }} transition={soft}>
            <ChevronDown size={14} strokeWidth={stroke} />
          </motion.span>
        )}
      </button>
      <AnimatePresence initial={false}>
        {open && (
          <motion.div className="activity-detail" {...collapse}>
            <p>{activity.detail}</p>
          </motion.div>
        )}
      </AnimatePresence>
    </motion.div>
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
            <ActivityRow key={a.id} activity={a} />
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

function Composer(props: { busy: boolean; onSend: (text: string) => void; onStop: () => void; hero: boolean }) {
  const [draft, setDraft] = useState("");
  const area = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    const el = area.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 220)}px`;
  }, [draft]);
  useEffect(() => {
    const key = (e: globalThis.KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        area.current?.focus();
      }
    };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, []);
  const submit = (e?: FormEvent) => {
    e?.preventDefault();
    if (props.busy || !draft.trim()) return;
    props.onSend(draft.trim());
    setDraft("");
  };
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      submit();
    }
  };
  return (
    <motion.form layoutId="composer" transition={spring} className={props.hero ? "s-composer lifted" : "s-composer"} onSubmit={submit}>
      <textarea ref={area} rows={1} value={draft} onChange={(e) => setDraft(e.target.value)} onKeyDown={onKey} placeholder="Ask Charm anything" aria-label="Message" />
      <div className="composer-row">
        <button type="button" className="icon-btn" aria-label="Attach a file" title="Attach a file">
          <Paperclip size={16} strokeWidth={stroke} />
        </button>
        {props.busy ? (
          <button type="button" className="send" aria-label="Stop" onClick={props.onStop}>
            <Square size={11} fill="currentColor" strokeWidth={0} />
          </button>
        ) : (
          <motion.button type="submit" className="send" aria-label="Send" disabled={!draft.trim()} whileTap={{ scale: 0.92 }}>
            <ArrowUp size={16} strokeWidth={2} />
          </motion.button>
        )}
      </div>
    </motion.form>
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
            <main className="hero-wrap">
              <motion.section className="hero" initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={ease}>
                <motion.h1 {...rise}>What should we work on?</motion.h1>
                <Composer hero busy={false} onSend={send} onStop={stop} />
                <motion.div className="chips" initial="hidden" animate="show" variants={{ show: { transition: { staggerChildren: 0.05, delayChildren: 0.1 } } }}>
                  {SUGGESTIONS.map((s) => (
                    <motion.button key={s} className="chip" onClick={() => send(s)} variants={{ hidden: { opacity: 0, y: 6 }, show: { opacity: 1, y: 0 } }} transition={ease}>
                      {s}
                    </motion.button>
                  ))}
                </motion.div>
              </motion.section>
            </main>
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
                <Composer hero={false} busy={busy} onSend={send} onStop={stop} />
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
