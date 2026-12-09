// The Harness tab: what Charm runs on right now, and the self-improvement loop at work on it.
import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { AnimatePresence, motion } from "motion/react";
import { Brain, Check, ChevronDown, Layers, Lock, PenLine, Repeat, Rocket, ScrollText, Search, Sparkles, Wrench } from "lucide-react";
import { STAGES, useHarness } from "../runtime";
import type { HarnessState, HarnessView, LoopAttempt, LoopIssue, LoopStage, LoopState } from "../runtime";
import { Markdown } from "./markdown";
import { stroke } from "./parts";
import { collapse, rise } from "./studio-motion";

// Statuses the loop picks up on its own, as in charm_improve.service.state.OPEN.
const OPEN = ["new", "rebuilt", "confirmed", "proposing"];

const STAGE_INFO: Record<LoopStage, { title: string; icon: typeof Search; blurb: string }> = {
  discover: { title: "Discover", icon: Search, blurb: "Reads every chat and files where the agent fell short, grouped into issues by cause." },
  replay: { title: "Replay", icon: Repeat, blurb: "Turns an issue's chats into scenarios and replays them on the current harness, with the director playing you, to see the problem happen again." },
  propose: { title: "Propose", icon: PenLine, blurb: "Writes a change to the harness (instructions, a skill, or a memory file) aimed at the cause." },
  promote: { title: "Promote", icon: Rocket, blurb: "Replays the chats on the old and new harness side by side. If the change fixes the issue and breaks nothing else, it becomes the next harness version. Risky ones wait for your approval." },
};

const TONE: Record<string, string> = {
  promoted: "good",
  promote: "good",
  fixed: "good",
  kept: "good",
  confirmed: "bad",
  reject: "bad",
  regressed: "bad",
  invalid: "bad",
  held: "wait",
  needs_you: "wait",
  flaky: "wait",
  unverified: "wait",
  proposing: "live",
};

// Statuses whose stored name reads wrong to a person.
const LABEL: Record<string, string> = { needs_you: "unsuccessful" };

function Tag({ value, label }: { value: string; label?: string }) {
  return <span className={`tag ${TONE[value] ?? ""}`}>{label ?? LABEL[value] ?? value.replace(/_/g, " ")}</span>;
}

// A card that opens and closes. `open` from outside wins until the person toggles it.
function Fold(props: { icon?: ReactNode; title: ReactNode; meta?: ReactNode; open?: boolean; className?: string; children: ReactNode }) {
  const [mine, setMine] = useState<boolean | null>(null);
  const open = mine ?? props.open ?? false;
  useEffect(() => setMine(null), [props.open]);
  return (
    <div className={`fold ${open ? "open" : ""} ${props.className ?? ""}`}>
      <button type="button" className="fold-head" onClick={() => setMine(!open)} aria-expanded={open}>
        {props.icon && <span className="fold-icon">{props.icon}</span>}
        <span className="fold-title">{props.title}</span>
        {props.meta && <span className="fold-meta">{props.meta}</span>}
        <ChevronDown size={15} strokeWidth={stroke} className="fold-chevron" />
      </button>
      <AnimatePresence initial={false}>
        {open && (
          <motion.div className="fold-body" {...collapse}>
            <div className="fold-inner">{props.children}</div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

function Empty({ children }: { children: ReactNode }) {
  return <p className="empty">{children}</p>;
}

function Stat({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="stat">
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}

function HarnessSection({ harness, error }: { harness: HarnessView | null; error: string | null }) {
  if (!harness) return <section className="h-section">{error ? <p className="banner-inline">{error}</p> : <Empty>Loading the harness…</Empty>}</section>;
  const memory = Object.entries(harness.memory);
  const waits = new Set(harness.waits);
  const model = harness.model.replace(/^openrouter:/, "").replace(/^[\w-]+\//, "");
  const changed = harness.prompts.length + harness.skills.length;
  return (
    <section className="h-section">
      <div className="h-head">
        <h2>Harness</h2>
        <p>Everything around the model that decides how Charm behaves. The loop below is allowed to change it.</p>
      </div>
      <div className="stats">
        <Stat label="Model" value={model} />
        <Stat label="Version" value={harness.harness_version ?? "built-in"} />
        <Stat label="Tools" value={harness.tools.length + harness.built_in.length} />
        <Stat label="Asks first" value={harness.waits.length} />
        <Stat label="Memory" value={`${memory.length} file${memory.length === 1 ? "" : "s"}`} />
      </div>
      <div className="folds">
        <Fold icon={<ScrollText size={15} strokeWidth={stroke} />} title="Instructions" meta={`${harness.instructions.split(/\s+/).length.toLocaleString()} words`}>
          <pre className="prose-pre">{harness.instructions}</pre>
        </Fold>
        <Fold icon={<Wrench size={15} strokeWidth={stroke} />} title="Tools" meta={`${harness.tools.length} + ${harness.built_in.length} built in`}>
          <p className="fine-left">
            <Lock size={11} strokeWidth={2} /> waits for your approval before it runs
          </p>
          <div className="tool-grid">
            {harness.tools.map((name) => (
              <span key={name} className={waits.has(name) ? "tool-chip waits" : "tool-chip"}>
                {waits.has(name) && <Lock size={11} strokeWidth={2} />}
                {name}
              </span>
            ))}
          </div>
          <p className="sub-label">Built into every agent</p>
          <div className="tool-grid">
            {harness.built_in.map((name) => (
              <span key={name} className={waits.has(name) ? "tool-chip faint waits" : "tool-chip faint"}>
                {waits.has(name) && <Lock size={11} strokeWidth={2} />}
                {name}
              </span>
            ))}
          </div>
        </Fold>
        <Fold icon={<Brain size={15} strokeWidth={stroke} />} title="Memory" meta={memory.length ? `${memory.length} file${memory.length === 1 ? "" : "s"}` : "empty"}>
          {memory.length ? (
            memory.map(([name, text]) => (
              <div className="kv" key={name}>
                <span>{name}</span>
                <pre>{text}</pre>
              </div>
            ))
          ) : (
            <Empty>Nothing remembered yet. Charm writes notes here that it reads at the start of every chat, and the loop may propose changes to them.</Empty>
          )}
          {harness.memory_left_out.length > 0 && <p className="fine-left">Too large to load: {harness.memory_left_out.join(", ")}</p>}
        </Fold>
        <Fold icon={<Layers size={15} strokeWidth={stroke} />} title={`What ${harness.harness_version ?? "this version"} changes`} meta={changed ? `${changed} change${changed === 1 ? "" : "s"}` : "nothing yet"}>
          {changed ? (
            <>
              {harness.prompts.length > 0 && <p>Rewritten instructions for: {harness.prompts.join(", ")}</p>}
              {harness.skills.length > 0 && <p>Skills added: {harness.skills.join(", ")}</p>}
            </>
          ) : (
            <Empty>The built-in harness, unchanged. Every promoted fix becomes a new version on top of this one.</Empty>
          )}
        </Fold>
      </div>
    </section>
  );
}

function IssueRow({ issue }: { issue: LoopIssue }) {
  return (
    <Fold
      className="row"
      title={
        <>
          <code>{issue.id}</code> {issue.title}
        </>
      }
      meta={
        <>
          <span className="muted">×{issue.count}</span> <Tag value={issue.status} />
        </>
      }
    >
      <p>{issue.problem}</p>
      <p className="muted">{issue.why_it_matters}</p>
      {issue.note && <p className="note">{issue.note}</p>}
      <ul className="evidence">
        {issue.evidence.slice(0, 4).map((e, i) => (
          <li key={i}>
            <q>{e.quote}</q>
            <span className="muted small">{e.trace_id.replace(/^live:/, "chat ").slice(0, 18)}</span>
          </li>
        ))}
      </ul>
    </Fold>
  );
}

const pct = (r: { passed: number; scored: number }) => (r.scored ? `${Math.round((100 * r.passed) / r.scored)}%` : "–");

function GateView({ attempt }: { attempt: LoopAttempt }) {
  const gate = attempt.gate!;
  return (
    <>
      <ul className="reasons">
        {gate.reasons.map((r, i) => (
          <li key={i}>{r}</li>
        ))}
      </ul>
      {gate.scenarios.length > 0 && (
        <table className="gate">
          <thead>
            <tr>
              <th>Scenario</th>
              <th>Role</th>
              <th>Before</th>
              <th>After</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {gate.scenarios.map((s) => (
              <tr key={s.id}>
                <td>
                  <code>{s.id}</code>
                </td>
                <td className="muted">{s.role}</td>
                <td>{pct(s.before)}</td>
                <td>{pct(s.after)}</td>
                <td>
                  <Tag value={s.verdict} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}

function stageCount(stage: LoopStage, loop: LoopState): string {
  const attempts = loop.issues.flatMap((i) => i.attempts);
  switch (stage) {
    case "discover":
      return `${loop.issues.length} issues from ${loop.traces_read} chats`;
    case "replay": {
      const tried = loop.issues.filter((i) => i.scenarios?.length);
      return tried.length ? `${tried.length} issue${tried.length === 1 ? "" : "s"} replayed` : "not run yet";
    }
    case "propose":
      return attempts.length ? `${attempts.length} change${attempts.length === 1 ? "" : "s"} written` : "not run yet";
    case "promote": {
      // Every tested change gets a candidate version on top of the built-in one. One became live if a later change was
      // built on it, or if its attempt says it was promoted. Older attempts drop off the issue list,
      // so the versions are the full record.
      const tested = loop.versions.filter((v) => v.parent);
      const changes = new Set(tested.map((v) => v.version));
      const live = new Set(tested.flatMap((v) => (changes.has(v.parent!) ? [v.parent!] : [])));
      for (const a of attempts) if (a.gate?.promoted && a.gate.candidate_version) live.add(a.gate.candidate_version);
      return tested.length ? `${live.size}/${tested.length} promoted` : "not run yet";
    }
  }
}

// Issues and attempts carry no dates, so "old" means finished: an issue the loop is done with
// (not open, not waiting on you), an attempt a later one replaced, a harness version past the last few.
const WAITING = ["held", "needs_you"];
const RECENT_VERSIONS = 3;
const oldIssue = (issue: LoopIssue) => !OPEN.includes(issue.status) && !WAITING.includes(issue.status);
const oldAttempt = (issue: LoopIssue, attempt: LoopAttempt) => oldIssue(issue) || attempt.number < Math.max(...issue.attempts.map((a) => a.number));

// Each stage remembers its own choice; old items start hidden.
function useHideOld(stage: LoopStage): [boolean, () => void] {
  const key = `charm.harness.hideOld.${stage}`;
  const [hide, setHide] = useState(() => localStorage.getItem(key) !== "0");
  const toggle = () => {
    localStorage.setItem(key, hide ? "0" : "1");
    setHide(!hide);
  };
  return [hide, toggle];
}

function HideOld({ hide, hidden, onToggle }: { hide: boolean; hidden: number; onToggle: () => void }) {
  return (
    <button type="button" className={`hide-old ${hide ? "on" : ""}`} onClick={onToggle} aria-pressed={hide}>
      <span className="hide-old-switch" />
      Hide old
      {hide && hidden > 0 && <span className="muted">· {hidden} hidden</span>}
    </button>
  );
}

function StageBody({ stage, loop }: { stage: LoopStage; loop: LoopState }) {
  const [hide, toggle] = useHideOld(stage);
  const all = loop.issues.flatMap((issue) => issue.attempts.map((attempt) => ({ issue, attempt })));
  const keepIssue = (issue: LoopIssue) => !hide || !oldIssue(issue);
  const issues = loop.issues.filter(keepIssue);
  const withAttempts = all.filter(({ issue, attempt }) => !hide || !oldAttempt(issue, attempt));
  const versions = hide ? loop.versions.slice(-RECENT_VERSIONS) : loop.versions;
  const tried = loop.issues.filter((i) => i.scenarios?.length || i.status === "unreplayable");
  const gatedAll = all.filter(({ attempt }) => attempt.gate);
  const gated = withAttempts.filter(({ attempt }) => attempt.gate);
  const hidden = {
    discover: loop.issues.length - issues.length,
    replay: tried.length - tried.filter(keepIssue).length,
    propose: all.length - withAttempts.length,
    promote: gatedAll.length - gated.length + loop.versions.length - versions.length,
  }[stage];
  return (
    <>
      <HideOld hide={hide} hidden={hidden} onToggle={toggle} />
      <StageItems stage={stage} loop={loop} issues={issues} tried={tried.filter(keepIssue)} withAttempts={withAttempts} gated={gated} versions={versions} hidden={hidden} />
    </>
  );
}

type Pair = { issue: LoopIssue; attempt: LoopAttempt };

function StageItems(props: { stage: LoopStage; loop: LoopState; issues: LoopIssue[]; tried: LoopIssue[]; withAttempts: Pair[]; gated: Pair[]; versions: LoopState["versions"]; hidden: number }) {
  const { stage, loop, issues, tried, withAttempts, gated, versions, hidden } = props;
  const allOld = hidden > 0 ? <Empty>Nothing current. Turn off Hide old to see the {hidden} finished.</Empty> : null;
  switch (stage) {
    case "discover":
      return issues.length ? (
        <div className="rows">
          {issues.map((issue) => (
            <IssueRow key={issue.id} issue={issue} />
          ))}
        </div>
      ) : (
        allOld ?? <Empty>No issues yet. Discover reads the chats in your trace folder.</Empty>
      );
    case "replay": {
      return tried.length ? (
        <div className="rows">
          {tried.map((issue) => (
            <div className="line-item" key={issue.id}>
              <div className="line-top">
                <span>
                  <code>{issue.id}</code> {issue.title}
                </span>
                <Tag value={issue.status} />
              </div>
              <div className="chips-left">
                {(issue.scenarios ?? []).map((s) => (
                  <span className="scenario" key={s.id}>
                    <code>{s.id}</code> <Tag value={s.verdict || "pending"} />
                  </span>
                ))}
              </div>
              {issue.note && <p className="note">{issue.note}</p>}
            </div>
          ))}
        </div>
      ) : (
        allOld ?? <Empty>No issue has been replayed yet. The loop rebuilds an issue's chats as scenarios to check the problem is real.</Empty>
      );
    }
    case "propose":
      return withAttempts.length ? (
        <div className="rows">
          {withAttempts.map(({ issue, attempt }) => (
            <Fold
              key={`${issue.id}-${attempt.number}`}
              className="row"
              title={
                <>
                  <code>{issue.id}</code> attempt {attempt.number}
                </>
              }
              meta={<Tag value={attempt.decision || "pending"} />}
            >
              {attempt.proposal ? <Markdown text={attempt.proposal} /> : <Empty>The proposal file is gone.</Empty>}
              {attempt.errors.length > 0 && (
                <ul className="reasons bad">
                  {attempt.errors.map((e, i) => (
                    <li key={i}>{e}</li>
                  ))}
                </ul>
              )}
            </Fold>
          ))}
        </div>
      ) : (
        allOld ?? <Empty>No change written yet. Propose runs once replay shows the problem is real.</Empty>
      );
    case "promote": {
      const held = loop.issues.filter((i) => WAITING.includes(i.status));
      return (
        <>
          {gated.length > 0 && (
            <div className="rows">
              {gated.map(({ issue, attempt }) => (
                <Fold
                  key={`${issue.id}-${attempt.number}`}
                  className="row"
                  title={
                    <>
                      <code>{issue.id}</code> attempt {attempt.number}
                    </>
                  }
                  meta={<Tag value={attempt.gate!.decision} />}
                >
                  <GateView attempt={attempt} />
                </Fold>
              ))}
            </div>
          )}
          <ol className="versions">
            {versions.map((v) => (
              <li key={v.version}>
                <span className="version-dot" />
                <div>
                  <strong>{v.version}</strong> <span className="muted small">{new Date(v.created_at).toLocaleString()}</span>
                  <p className="muted">{v.rationale}</p>
                </div>
              </li>
            ))}
          </ol>
          {loop.versions.length === 0 && <Empty>The harness store is not set up yet.</Empty>}
          {held.map((issue) => (
            <div className="line-item" key={issue.id}>
              <div className="line-top">
                <span>
                  <code>{issue.id}</code> {issue.title}
                </span>
                <Tag value={issue.status} />
              </div>
              {issue.note && <p className="note">{issue.note}</p>}
            </div>
          ))}
        </>
      );
    }
  }
}

function elapsed(since: number | null): string {
  if (!since) return "";
  const s = Math.max(0, Math.round((Date.now() - since) / 1000));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

function useTicker(on: boolean) {
  const [, setNow] = useState(0);
  useEffect(() => {
    if (!on) return;
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, [on]);
}

// One run's lines for one stage, appearing as they arrive.
function Console({ lines, live }: { lines: string[]; live: boolean }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (box.current) box.current.scrollTop = box.current.scrollHeight;
  }, [lines.length]);
  return (
    <div className="console" ref={box}>
      <AnimatePresence initial={false}>
        {lines.map((line, i) => (
          <motion.div key={i} className="console-line" {...rise}>
            <span className="console-caret">›</span>
            {line.trim()}
          </motion.div>
        ))}
      </AnimatePresence>
      {live && <div className="console-line working">working…</div>}
    </div>
  );
}

function LoopSection({ state }: { state: HarnessState }) {
  const { loop, loopError, run, start } = state;
  useTicker(run.running);
  // The stage that goes live is brought into view once it has had a moment to open.
  const live = useRef<HTMLLIElement>(null);
  useEffect(() => {
    if (!run.running) return;
    const id = setTimeout(() => live.current?.scrollIntoView({ behavior: "smooth", block: "nearest" }), 400);
    return () => clearTimeout(id);
  }, [run.stage, run.running]);
  if (!loop) return <section className="h-section">{loopError ? <p className="banner-inline">{loopError}</p> : <Empty>Loading the loop…</Empty>}</section>;
  const next = loop.issues.find((i) => OPEN.includes(i.status));
  const reached = new Set(run.events.map((e) => e.stage));
  const order = (s: LoopStage | null) => (s ? STAGES.indexOf(s) : -1);
  return (
    <section className="h-section">
      <div className="h-head">
        <h2>Self-improvement loop</h2>
        <p>Charm reads its own chats, finds where it fell short, writes a fix to its harness, and keeps the fix only if replays prove it works.</p>
      </div>
      <div className="run-bar">
        {run.running ? (
          <span className="run-live">
            <i className="dot pulse" /> {run.kind === "discover" ? "Discovering" : `Working on ${run.issue ?? next?.id ?? "the top issue"}`} · {STAGE_INFO[run.stage ?? "discover"].title} · {elapsed(run.startedAt)}
          </span>
        ) : (
          <>
            <button className="btn" onClick={() => start("discover")}>
              <Sparkles size={14} strokeWidth={stroke} /> Discover issues
            </button>
            <span className="muted small">Calls the review model. The loop itself runs on its own (npm run improve:auto).</span>
          </>
        )}
      </div>
      {run.error && <p className="banner-inline">{run.error}</p>}
      <ol className="track">
        {STAGES.map((stage, index) => {
          const info = STAGE_INFO[stage];
          const Icon = info.icon;
          const active = run.running && run.stage === stage;
          const done = !active && reached.has(stage) && (order(run.stage) > index || !run.running);
          const lines = run.events.filter((e) => e.stage === stage).map((e) => e.text);
          return (
            <li key={stage} className={`stage ${active ? "active" : ""} ${done ? "done" : ""}`} ref={active ? live : undefined}>
              <span className="stage-node">{done ? <Check size={13} strokeWidth={2.4} /> : <span>{index + 1}</span>}</span>
              <Fold
                open={active || (!run.running && run.stage === stage && lines.length > 0) || undefined}
                icon={<Icon size={15} strokeWidth={stroke} />}
                title={info.title}
                meta={active ? <span className="live-tag">live</span> : stageCount(stage, loop)}
              >
                <p className="muted blurb">{info.blurb}</p>
                {lines.length > 0 && <Console lines={lines} live={active} />}
                <StageBody stage={stage} loop={loop} />
              </Fold>
            </li>
          );
        })}
      </ol>
    </section>
  );
}

export function HarnessPage() {
  const state = useHarness();
  return (
    <main className="harness-wrap">
      <div className="scroll">
        <div className="harness">
          <HarnessSection harness={state.harness} error={state.harnessError} />
          <LoopSection state={state} />
        </div>
      </div>
    </main>
  );
}

