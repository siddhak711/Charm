// Pieces shared by the live chat and the design preview, so the two cannot drift apart.
import "@fontsource-variable/geist";
import "@fontsource-variable/geist-mono";
import { useEffect, useRef, useState } from "react";
import type { FormEvent, KeyboardEvent, ReactNode } from "react";
import { AnimatePresence, motion } from "motion/react";
import {
  ArrowUp,
  Calendar,
  Check,
  ChevronDown,
  Clock,
  FileText,
  Globe,
  ListChecks,
  Loader,
  Lock,
  Mail,
  MessageCircle,
  Plane,
  Plus,
  Search,
  Sparkles,
  Square,
  User,
  Video,
  Wrench,
  X,
} from "lucide-react";
import type { ActivityIcon } from "./tools";
import { collapse, pop, rise, soft, spring } from "./studio-motion";
import "./studio.css";
import "./poetic.css";

export const stroke = 1.6;

const ICONS: Record<ActivityIcon, typeof Calendar> = {
  calendar: Calendar,
  search: Search,
  mail: Mail,
  globe: Globe,
  file: FileText,
  clock: Clock,
  list: ListChecks,
  lock: Lock,
  tool: Wrench,
  video: Video,
  user: User,
  message: MessageCircle,
};

// A four-leaf clover: a lucky charm.
const LEAF = "M12 11.1C9.3 9.5 7.3 7.8 7.8 5.8C8.2 4.1 10.4 3.5 12 5.1C13.6 3.5 15.8 4.1 16.2 5.8C16.7 7.8 14.7 9.5 12 11.1Z";
export function Mark() {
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
// Children may be a function that gets a way to close it.
export function Popover(props: { label: string; icon: ReactNode; meta?: string; hideLabel?: boolean; children: ReactNode | ((close: () => void) => ReactNode) }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const down = (e: MouseEvent) => {
      const target = e.target as Element;
      // A click inside a popup dialog (the vault form) is not a click away from the popover.
      if (!ref.current?.contains(target) && !target.closest?.(".popup-backdrop")) setOpen(false);
    };
    const key = (e: globalThis.KeyboardEvent) => e.key === "Escape" && !document.querySelector(".popup-backdrop") && setOpen(false);
    document.addEventListener("mousedown", down);
    document.addEventListener("keydown", key);
    return () => {
      document.removeEventListener("mousedown", down);
      document.removeEventListener("keydown", key);
    };
  }, [open]);
  const close = () => setOpen(false);
  return (
    <div className="pop-anchor" ref={ref}>
      <button type="button" className="top-btn" aria-label={props.label} aria-expanded={open} onClick={() => setOpen(!open)}>
        {props.icon}
        {!props.hideLabel && <span className="top-btn-label">{props.label}</span>}
        {props.meta && <span className="top-btn-meta">{props.meta}</span>}
      </button>
      <AnimatePresence>
        {open && (
          <motion.div className="popover" role="dialog" aria-label={props.label} {...pop} style={{ transformOrigin: "top right" }}>
            {typeof props.children === "function" ? props.children(close) : props.children}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

export type ActivityStatus = "running" | "done" | "failed" | "waiting";

// One line of what the agent did. Expands to show detail when there is any.
export function ActivityRow(props: { icon: ActivityIcon; title: string; status: ActivityStatus; detail?: ReactNode; note?: string; action?: ReactNode }) {
  const [open, setOpen] = useState(false);
  const Icon = ICONS[props.icon];
  const expandable = Boolean(props.detail);
  return (
    <motion.div className={`activity ${props.status}`} layout="position" {...rise}>
      <div className="activity-line">
        <button type="button" className="activity-head" onClick={() => expandable && setOpen(!open)} aria-expanded={expandable ? open : undefined} disabled={!expandable}>
          <span className="activity-icon">
            {props.status === "running" ? <Loader size={14} strokeWidth={stroke} className="spin" /> : <Icon size={14} strokeWidth={stroke} />}
          </span>
          <span className={props.status === "running" ? "activity-title shimmer" : "activity-title"}>{props.title}</span>
          {props.status === "done" && <Check size={13} strokeWidth={2} className="activity-check" />}
          {props.status === "failed" && <X size={13} strokeWidth={2} className="activity-x" />}
          {props.note && <span className="activity-note">{props.note}</span>}
          {expandable && (
            <motion.span className="chev" animate={{ rotate: open ? 180 : 0 }} transition={soft}>
              <ChevronDown size={14} strokeWidth={stroke} />
            </motion.span>
          )}
        </button>
        {props.action}
      </div>
      <AnimatePresence initial={false}>
        {open && (
          <motion.div className="activity-detail" {...collapse}>
            <div className="activity-detail-body">{props.detail}</div>
          </motion.div>
        )}
      </AnimatePresence>
    </motion.div>
  );
}

// The message box. Controlled, so the caller decides what happens to a draft before it is sent.
export function Composer(props: {
  value: string;
  onChange: (value: string) => void;
  onSubmit: () => void;
  onStop: () => void;
  busy: boolean;
  disabled?: boolean;
  locked?: boolean;
  placeholder?: string;
  lifted?: boolean;
}) {
  const area = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    const el = area.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 220)}px`;
  }, [props.value]);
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
  const blocked = props.disabled || props.locked;
  const submit = (e?: FormEvent) => {
    e?.preventDefault();
    if (props.busy || blocked || !props.value.trim()) return;
    props.onSubmit();
  };
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      submit();
    }
  };
  return (
    <motion.form layoutId="composer" transition={spring} className={props.lifted ? "s-composer lifted" : "s-composer"} onSubmit={submit}>
      <textarea
        ref={area}
        rows={1}
        value={props.value}
        onChange={(e) => props.onChange(e.target.value)}
        onKeyDown={onKey}
        placeholder={props.placeholder ?? "Ask Charm anything"}
        aria-label="Message"
        disabled={props.disabled}
        readOnly={props.locked}
        autoFocus
      />
      <div className="composer-row">
        <button type="button" className="icon-btn" aria-label="Attach a file" title="Attaching files is coming soon" disabled>
          <Plus size={17} strokeWidth={stroke} />
        </button>
        {props.busy ? (
          <button type="button" className="send" aria-label="Stop" title="Stop" onClick={props.onStop}>
            <Square size={11} fill="currentColor" strokeWidth={0} />
          </button>
        ) : (
          <motion.button type="submit" className="send" aria-label="Send" disabled={!props.value.trim() || blocked} whileTap={{ scale: 0.92 }}>
            <ArrowUp size={16} strokeWidth={2} />
          </motion.button>
        )}
      </div>
    </motion.form>
  );
}

// A suggestion drawn like an attached file: a colored tile, the request, and what it touches.
const KINDS: { match: RegExp; icon: typeof Calendar; color: string; label: string }[] = [
  { match: /calendar|week|meeting/i, icon: Calendar, color: "#3279fc", label: "Calendar" },
  { match: /mail|inbox|unread/i, icon: Mail, color: "#e5484d", label: "Email" },
  { match: /flight|trip|travel/i, icon: Plane, color: "#221fc3", label: "Travel" },
];
function SuggestionTile({ text }: { text: string }) {
  const kind = KINDS.find((k) => k.match.test(text)) ?? { icon: Sparkles, color: "#21201c", label: "Task" };
  const Icon = kind.icon;
  return (
    <>
      <span className="chip-tile" style={{ background: kind.color }}>
        <Icon size={16} strokeWidth={1.8} />
      </span>
      <span className="chip-text">
        <strong>{text}</strong>
        <span>{kind.label}</span>
      </span>
    </>
  );
}

// The greeting, centered message box and suggestions shown before the first message.
export function Hero(props: { suggestions: string[]; onPick: (text: string) => void; children: ReactNode }) {
  return (
    <main className="hero-wrap">
      <motion.section className="hero" initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: 0.3 }}>
        <motion.h1 {...rise}>What should we work on?</motion.h1>
        {props.children}
        <motion.div className="chips" initial="hidden" animate="show" variants={{ show: { transition: { staggerChildren: 0.05, delayChildren: 0.1 } } }}>
          {props.suggestions.map((s) => (
            <motion.button key={s} className="chip" onClick={() => props.onPick(s)} variants={{ hidden: { opacity: 0, y: 6 }, show: { opacity: 1, y: 0 } }}>
              <SuggestionTile text={s} />
            </motion.button>
          ))}
        </motion.div>
      </motion.section>
    </main>
  );
}

export const SUGGESTIONS = ["Plan my week from my calendar", "Catch me up on unread email", "Find a flight to Lisbon"];
