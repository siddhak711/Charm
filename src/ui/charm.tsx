// The live chat: one conversation with the agent per task, with a list to switch between them.
import { useEffect, useRef, useState } from "react";
import { AnimatePresence, LayoutGroup, MotionConfig, motion } from "motion/react";
import { Check, Download, Flag, KeyRound, MessageSquare, MessagesSquare, MoreHorizontal, Plug, ShieldCheck, ShieldOff, SquarePen, Trash2, Workflow, X } from "lucide-react";
import { hasCardNumber, madeFile, providerLabel, spotSecret, useBypass, useChat, useConnections, useVault, withoutSecret } from "../runtime";
import type { Chat, ChatSummary, ConnectionsState, Decision, Message, SpottedSecret, ToolCall } from "../runtime";
import { Markdown } from "./markdown";
import { ActivityRow, Composer, Hero, Mark, Popover, SUGGESTIONS, stroke } from "./parts";
import { describe, email, fields, request } from "./tools";
import { rise } from "./studio-motion";
import { ReportForm } from "./report";
import { HarnessPage } from "./harness";
import { Popup, SecretForm, SecretLine, SpottedForm, VaultContent } from "./vault";

const demo = providerLabel() === "mock";

// A request that waits for the person: what the tool will do, in plain words, with Approve and Decline.
function ApprovalCard({ tool, onDecide }: { tool: ToolCall; onDecide: (decision: Decision) => void }) {
  const mail = email(tool);
  const rows = mail ? [] : fields(tool);
  return (
    <motion.div className="card" layout {...rise}>
      <div className="card-head">
        <strong>{request(tool)}</strong>
      </div>
      {mail ? (
        <>
          <dl className="email">
            <div>
              <dt>To</dt>
              <dd>{mail.to}</dd>
            </div>
            {mail.subject && (
              <div>
                <dt>Subject</dt>
                <dd>{mail.subject}</dd>
              </div>
            )}
          </dl>
          <p className="email-body">{mail.body}</p>
        </>
      ) : (
        rows.length > 0 && (
          <dl className="email">
            {rows.map(([label, value]) => (
              <div key={label}>
                <dt>{label}</dt>
                <dd>{value}</dd>
              </div>
            ))}
          </dl>
        )
      )}
      <div className="card-actions">
        <button className="btn primary" onClick={() => onDecide("approve")}>
          Approve
        </button>
        <button className="btn" onClick={() => onDecide("reject")}>
          Decline
        </button>
      </div>
    </motion.div>
  );
}

function Detail({ tool }: { tool: ToolCall }) {
  return (
    <>
      {tool.input && (
        <div className="kv">
          <span>Asked</span>
          <pre>{tool.input}</pre>
        </div>
      )}
      {tool.output && (
        <div className="kv">
          <span>Got back</span>
          <pre>{tool.output}</pre>
        </div>
      )}
    </>
  );
}

type AccountState = ConnectionsState["accounts"][number];

// Composio's toolkit names, mapped to the account the Connections menu links.
const TOOLKITS: Record<string, AccountState["key"]> = { gmail: "gmail", googledrive: "drive", googledocs: "drive", googlecalendar: "calendar", granola_mcp: "granola" };

// The account a failed tool needed but the person has not linked, if that is why it failed.
function missingAccount(output: string, accounts: AccountState[]): AccountState | undefined {
  const toolkit = /no connected account.*toolkit (\w+)/i.exec(output)?.[1]?.toLowerCase();
  return toolkit ? accounts.find((a) => a.key === TOOLKITS[toolkit]) : undefined;
}

// The agent asked the person to link an account: a Connect button, or "Connected" once they have.
function ConnectRequest({ tool, accounts }: { tool: ToolCall; accounts: AccountState[] }) {
  const asked = /"account"\s*:\s*"([^"]+)"/.exec(tool.input)?.[1] ?? tool.input;
  const account = accounts.find((a) => a.label.toLowerCase() === asked.trim().toLowerCase());
  if (!account) return null;
  const linked = account.state === "connected";
  const action = linked ? undefined : (
    <button className="btn primary" onClick={account.connect}>
      Connect {account.label}
    </button>
  );
  return <ActivityRow icon="user" title={`${account.label} needs to be connected`} status={linked ? "done" : "failed"} note={linked ? "Connected" : undefined} action={action} />;
}

function ToolView({ tool, pending, accounts, onDecide, onReopen }: { tool: ToolCall; pending: boolean; accounts: AccountState[]; onDecide: (d: Decision) => void; onReopen: () => void }) {
  if (tool.secret) return <SecretLine tool={tool} onReopen={onReopen} />;
  if (tool.status === "pending-approval") return <ApprovalCard tool={tool} onDecide={onDecide} />;
  const done = tool.output !== undefined || !pending || tool.status === "rejected";
  const described = describe(tool, done);
  const { icon } = described;
  // A declined action never happened, so it reads as what was asked, not as done.
  const title = tool.status === "rejected" ? request(tool).replace(/^Allow Charm to /, "").replace(/\?$/, "").replace(/^\w/, (c) => c.toUpperCase()) : described.title;
  if (tool.name === "ask_to_connect") return <ConnectRequest tool={tool} accounts={accounts} />;
  const failed = tool.status === "rejected" || /^error\b/i.test(tool.output?.trim() ?? "");
  const status = failed ? "failed" : done ? "done" : "running";
  const missing = tool.output ? missingAccount(tool.output, accounts) : undefined;
  const note = tool.status === "rejected" ? "Declined" : missing ? `${missing.label} not connected` : failed ? "Failed" : tool.status === "approved" ? "Approved" : undefined;
  const file = madeFile(tool);
  const action =
    missing && missing.state !== "connected" ? (
      <button className="btn" onClick={missing.connect}>
        Connect {missing.label}
      </button>
    ) : file ? (
      <a className="btn" href={file.url} download={file.name} title={`Download ${file.name}`}>
        <Download size={14} strokeWidth={stroke} /> Download
      </a>
    ) : undefined;
  return <ActivityRow icon={icon} title={title} status={status} note={note} action={action} detail={<Detail tool={tool} />} />;
}

function Turn({ message, accounts, onDecide, onReopen }: { message: Message; accounts: AccountState[]; onDecide: (id: string, d: Decision) => void; onReopen: (id: string) => void }) {
  if (message.role === "user")
    return (
      <motion.li className="turn user" layout="position" {...rise}>
        <p>{message.text}</p>
      </motion.li>
    );
  const thinking = message.pending && !message.text && message.tools.every((t) => t.output !== undefined || t.status);
  return (
    <motion.li className="turn assistant" layout="position" {...rise}>
      {message.tools.length > 0 && (
        <div className="activities">
          {message.tools.map((tool) => (
            <ToolView key={tool.id} tool={tool} pending={message.pending} accounts={accounts} onDecide={(d) => onDecide(tool.id, d)} onReopen={() => onReopen(tool.id)} />
          ))}
        </div>
      )}
      {thinking && <span className="shimmer thinking">Thinking</span>}
      {message.text && (
        <div className="md">
          <Markdown text={message.text} />
          {message.pending && <span className="caret" />}
        </div>
      )}
    </motion.li>
  );
}

function ConnectionsContent({ connections }: { connections: ConnectionsState }) {
  const rows: { key: string; label: string; state: "connected" | "disconnected" | "busy"; action?: () => void; actionLabel?: string; hint?: string }[] = [
    ...connections.accounts
      .filter((a) => a.state !== "hidden")
      .map((a) => ({ key: a.key, label: a.label, state: a.state as "connected" | "disconnected", action: a.connect, actionLabel: "Connect" })),
  ];
  if (connections.linkedin !== "hidden")
    rows.push({
      key: "linkedin",
      label: "LinkedIn",
      state: connections.linkedin === "connected" ? "connected" : connections.linkedin === "connecting" ? "busy" : "disconnected",
      action: connections.connectLinkedin,
      actionLabel: "Connect",
      hint: connections.linkedin === "connecting" ? "Finish signing in in the window that opened" : undefined,
    });
  if (connections.browser !== "hidden")
    rows.push({
      key: "browser",
      label: "Website sign-ins",
      state: connections.browser === "open" ? "busy" : "disconnected",
      action: connections.openBrowser,
      actionLabel: "Open browser",
      hint: connections.browser === "open" ? "Sign in to sites in the window that opened, then close it" : "Sign in to sites Charm should reach",
    });
  const connected = rows.filter((r) => r.state === "connected").length;
  return (
    <>
      <div className="pop-head">
        <strong>Connections</strong>
        <span>{rows.length ? `${connected} of ${rows.filter((r) => r.key !== "browser").length} accounts connected` : "Apps Charm can use for you"}</span>
      </div>
      {rows.length === 0 ? (
        <p className="pop-empty">{demo ? "You're in demo mode. Connections show up when Charm's agent is running." : "Checking what's available…"}</p>
      ) : (
        <ul className="pop-list">
          {rows.map((r) => (
            <li key={r.key}>
              <span className="pop-item-label">
                <i className={r.state === "connected" ? "dot" : r.state === "busy" ? "dot busy" : "dot off"} />
                <span className="stack">
                  <span>{r.label}</span>
                  {r.hint && <span className="muted small">{r.hint}</span>}
                </span>
              </span>
              {r.state === "connected" ? (
                <span className="muted">Connected</span>
              ) : r.state === "busy" ? (
                <span className="muted">Waiting…</span>
              ) : (
                <button className="pill-btn" onClick={r.action}>
                  {r.actionLabel}
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

function MoreContent({ onClear, close, empty }: { onClear: () => void; close: () => void; empty: boolean }) {
  const [confirm, setConfirm] = useState(false);
  return confirm ? (
    <div className="confirm-box">
      <p>Delete this chat? Charm forgets it on this page.</p>
      <div className="card-actions">
        <button
          className="btn small danger-btn"
          onClick={() => {
            onClear();
            close();
          }}
        >
          Delete
        </button>
        <button className="btn small" onClick={() => setConfirm(false)}>
          Keep
        </button>
      </div>
    </div>
  ) : (
    <button className="menu-item" onClick={() => setConfirm(true)} disabled={empty}>
      <Trash2 size={14} strokeWidth={stroke} /> Delete this chat
    </button>
  );
}

function ChatRow({ summary, chat, close }: { summary: ChatSummary; chat: Chat; close: () => void }) {
  const [asking, setAsking] = useState(false);
  const current = summary.id === chat.chatId;
  return (
    <li>
      <button
        className="chat-item"
        aria-current={current}
        onClick={() => {
          chat.open(summary.id);
          close();
        }}
      >
        <span className="chat-title">{summary.title}</span>
        {current && <Check size={14} strokeWidth={stroke} />}
      </button>
      {asking ? (
        <span className="confirm chat-delete">
          <button type="button" className="link-btn danger" onClick={() => chat.remove(summary.id)}>
            Delete
          </button>
          <button type="button" className="link-btn" onClick={() => setAsking(false)}>
            Keep
          </button>
        </span>
      ) : (
        <button type="button" className="icon-link chat-delete" onClick={() => setAsking(true)} aria-label={`Delete ${summary.title}`}>
          <Trash2 size={14} strokeWidth={stroke} />
        </button>
      )}
    </li>
  );
}

function ChatsContent({ chat, close }: { chat: Chat; close: () => void }) {
  return (
    <>
      <div className="pop-head">
        <strong>Chats</strong>
        <span>One chat per task keeps each one on its own.</span>
      </div>
      {chat.chats.length === 0 ? (
        <p className="pop-empty">No saved chats yet.</p>
      ) : (
        <ul className="pop-list chat-list">
          {chat.chats.map((c) => (
            <ChatRow key={c.id} summary={c} chat={chat} close={close} />
          ))}
        </ul>
      )}
      <button
        className="pop-foot"
        onClick={() => {
          chat.newChat();
          close();
        }}
      >
        <SquarePen size={14} strokeWidth={stroke} /> New chat
      </button>
    </>
  );
}

type View = "chat" | "harness";
const viewFromHash = (): View => (location.hash === "#harness" ? "harness" : "chat");

export function Charm() {
  const chat = useChat();
  // The page shown: the chat, or the Harness tab. Kept in the address so a reload stays put.
  const [view, setView] = useState<View>(viewFromHash);
  useEffect(() => {
    const onHash = () => setView(viewFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  const show = (next: View) => {
    history.replaceState(null, "", next === "harness" ? "#harness" : location.pathname + location.search);
    setView(next);
  };
  const connections = useConnections();
  const bypass = useBypass();
  const vault = useVault();
  const [draft, setDraft] = useState("");
  const [spotted, setSpotted] = useState<SpottedSecret | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [errorHidden, setErrorHidden] = useState<string | null>(null);
  // The secret request shown as a popup: the one the agent is waiting on, unless the user set it aside,
  // or a declined one the user chose to fill in after all.
  const [hidden, setHidden] = useState<string | null>(null);
  const [reopened, setReopened] = useState<string | null>(null);
  const [scrolled, setScrolled] = useState(false);
  const [reporting, setReporting] = useState(false);
  const scroller = useRef<HTMLDivElement>(null);
  const pinned = useRef(true);
  const tools = chat.messages.flatMap((message) => message.tools);
  const waiting = tools.find((tool) => tool.secret && tool.status === "pending-approval");
  const asking = waiting && waiting.id !== hidden ? waiting : tools.find((tool) => tool.secret && tool.id === reopened && tool.status === "rejected");
  const empty = chat.messages.length === 0;

  // Another chat opens at its latest message, whatever the last one was scrolled to.
  useEffect(() => {
    pinned.current = true;
  }, [chat.chatId]);

  // Follow new content only while the reader is at the bottom, so scrolling back to read is never interrupted.
  useEffect(() => {
    const el = scroller.current;
    if (el && pinned.current) el.scrollTop = el.scrollHeight;
  }, [chat.messages]);

  const onScroll = () => {
    const el = scroller.current;
    if (!el) return;
    setScrolled(el.scrollTop > 4);
    pinned.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
  };

  const send = (text: string) => {
    pinned.current = true;
    chat.send(text);
  };

  const submit = () => {
    if (chat.busy || chat.awaitingApproval || spotted || !draft.trim()) return;
    setNotice(null);
    if (hasCardNumber(draft)) {
      setNotice("That looks like a card number. Charm doesn't take card numbers, so the message wasn't sent.");
      return;
    }
    const found = spotSecret(draft);
    if (found) return setSpotted(found);
    send(draft);
    setDraft("");
  };

  // The message box is locked while a caught secret is held, so the message sent is the one that was checked.
  const sendSaved = (label: string, value: string) => {
    if (!spotted) return;
    send(withoutSecret(draft, spotted, value, label));
    setDraft("");
    setSpotted(null);
  };

  // The user says it was not a secret after all. Their call: the message goes out as written.
  const sendAsWritten = () => {
    send(draft);
    setDraft("");
    setSpotted(null);
  };

  const answer = (tool: ToolCall, decision: Decision) => {
    if (tool.status === "pending-approval") return chat.decide(tool.id, decision);
    setReopened(null);
    if (decision === "approve") chat.secretSaved(tool.id, tool.secret?.label ?? tool.name);
  };

  const reopen = (toolId: string) => (waiting?.id === toolId ? setHidden(null) : setReopened(toolId));

  const composer = (
    <Composer
      value={draft}
      onChange={(value) => {
        setDraft(value);
        setNotice(null);
      }}
      onSubmit={submit}
      onStop={chat.stop}
      busy={chat.busy}
      disabled={chat.awaitingApproval}
      locked={!!spotted}
      placeholder={chat.awaitingApproval ? "Answer the request above" : undefined}
      lifted={empty}
    />
  );
  const shownError = connections.error ?? bypass.error;
  const error = shownError && shownError !== errorHidden ? shownError : null;

  return (
    <MotionConfig reducedMotion="user">
      <div className="studio" data-theme="system">
        <header className={scrolled && !empty ? "topbar scrolled" : "topbar"}>
          <div className="brand">
            <Mark />
            <span className="name">Charm</span>
            <span
              className="status"
              role="status"
              aria-label={demo ? "Demo mode" : "Online"}
              title={demo ? "Replies are simulated. Start the agent for real ones." : "Online"}
            >
              <i className={demo ? "dot busy" : "dot"} />
              {demo && "Demo"}
            </span>
            {!demo && (
              <div className="view-switch" role="tablist" aria-label="Page">
                {(["chat", "harness"] as const).map((name) => (
                  <button key={name} type="button" role="tab" aria-selected={view === name} className={view === name ? "view-btn on" : "view-btn"} onClick={() => show(name)}>
                    {view === name && <motion.span className="view-pill" layoutId="view-pill" />}
                    {name === "chat" ? <MessageSquare size={14} strokeWidth={stroke} /> : <Workflow size={14} strokeWidth={stroke} />}
                    <span>{name === "chat" ? "Chat" : "Harness"}</span>
                  </button>
                ))}
              </div>
            )}
          </div>
          <div className="top-actions">
            {bypass.on !== null && (
              <button
                type="button"
                className={bypass.on ? "top-btn bypass-on" : "top-btn"}
                onClick={bypass.toggle}
                aria-pressed={bypass.on}
                title={
                  bypass.on
                    ? "Bypass is on: the agent acts without asking, except to send an email or message or hand in coursework. Click to ask first again."
                    : "The agent asks before it sends, pays, submits or deletes. Click to stop asking, except for emails, messages and coursework."
                }
              >
                {bypass.on ? <ShieldOff size={15} strokeWidth={stroke} /> : <ShieldCheck size={15} strokeWidth={stroke} />}
                <span className="top-btn-label">{bypass.on ? "Bypass on" : "Ask first"}</span>
              </button>
            )}
            {!demo && view === "chat" && (
              <button type="button" className="top-btn" onClick={() => setReporting(true)} disabled={empty || chat.busy}>
                <Flag size={15} strokeWidth={stroke} />
                <span className="top-btn-label">Report issue</span>
              </button>
            )}
            {view === "chat" && (
              <button type="button" className="top-btn" onClick={chat.newChat} disabled={empty}>
                <SquarePen size={15} strokeWidth={stroke} />
                <span className="top-btn-label">New chat</span>
              </button>
            )}
            {view === "chat" && (
              <Popover label="Chats" icon={<MessagesSquare size={15} strokeWidth={stroke} />} meta={chat.chats.length ? `${chat.chats.length}` : undefined}>
                {(close) => <ChatsContent chat={chat} close={close} />}
              </Popover>
            )}
            <Popover label="Connections" icon={<Plug size={15} strokeWidth={stroke} />}>
              <ConnectionsContent connections={connections} />
            </Popover>
            {vault.enabled && (
              <Popover label="Vault" icon={<KeyRound size={15} strokeWidth={stroke} />} meta={vault.entries.length ? `${vault.entries.length}` : undefined}>
                <VaultContent vault={vault} />
              </Popover>
            )}
            <Popover label="More" hideLabel icon={<MoreHorizontal size={16} strokeWidth={stroke} />}>
              {(close) => <MoreContent onClear={chat.remove} close={close} empty={empty} />}
            </Popover>
          </div>
        </header>
        <AnimatePresence>
          {error && (
            <motion.div className="banner" {...rise}>
              <span>{error}</span>
              <button className="icon-btn small" aria-label="Dismiss" onClick={() => setErrorHidden(error)}>
                <X size={14} strokeWidth={stroke} />
              </button>
            </motion.div>
          )}
        </AnimatePresence>
        {view === "harness" ? (
          <HarnessPage />
        ) : (
        <LayoutGroup>
          {empty ? (
            <Hero suggestions={SUGGESTIONS} onPick={send}>
              {composer}
            </Hero>
          ) : (
            <main className="thread-wrap">
              <div className="scroll" ref={scroller} onScroll={onScroll}>
                <ul className="thread" key={chat.chatId}>
                  <AnimatePresence initial={false}>
                    {chat.messages.map((message) => (
                      <Turn key={message.id} message={message} accounts={connections.accounts} onDecide={chat.decide} onReopen={reopen} />
                    ))}
                  </AnimatePresence>
                </ul>
              </div>
              <div className="dock">
                <AnimatePresence>
                  {notice && (
                    <motion.p className="notice" role="alert" {...rise}>
                      {notice}
                    </motion.p>
                  )}
                </AnimatePresence>
                {composer}
                <p className="fine">
                  {bypass.on
                    ? "Bypass is on: Charm acts without asking, except to send an email or message or hand in coursework."
                    : "Charm asks before anything that sends, pays, or deletes."}
                </p>
              </div>
            </main>
          )}
        </LayoutGroup>
        )}
        {view === "chat" && empty && notice && (
          <p className="notice floating" role="alert">
            {notice}
          </p>
        )}
        <AnimatePresence>
          {asking && (
            <Popup key={asking.id} label={asking.secret!.label} onClose={() => (asking === waiting ? setHidden(asking.id) : setReopened(null))}>
              <SecretForm tool={asking} onDecide={(decision) => answer(asking, decision)} />
            </Popup>
          )}
          {reporting && (
            <Popup key="report" label="Report an issue" onClose={() => setReporting(false)}>
              <ReportForm
                onDone={() => {
                  setReporting(false);
                  setNotice("Report saved. The review step will read it with this chat.");
                }}
              />
            </Popup>
          )}
          {spotted && !asking && (
            <Popup key="spotted" label="Save to the vault" onClose={() => setSpotted(null)}>
              <SpottedForm spotted={spotted} onSaved={sendSaved} onBack={() => setSpotted(null)} onNotSecret={sendAsWritten} />
            </Popup>
          )}
        </AnimatePresence>
      </div>
    </MotionConfig>
  );
}

