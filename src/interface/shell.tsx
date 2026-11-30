// Layer 8: interface. The frame around the app: one tab for the chat, one for the eval dashboard.
// Imports: ui.
import { useEffect, useState } from "react";
import { App } from "../ui";
import "./shell.css";

type Tab = "chat" | "evals";
const TABS: { id: Tab; label: string }[] = [
  { id: "chat", label: "Chat" },
  { id: "evals", label: "Evals" },
];
// Served by the dev server, which rebuilds the page from the saved runs on every load.
const DASHBOARD = "/evals/dashboard.html";

const fromHash = (): Tab => (window.location.hash === "#evals" ? "evals" : "chat");

export function Shell() {
  const [tab, setTab] = useState<Tab>(fromHash);
  // The dashboard loads the first time its tab is opened, not with the chat.
  const [opened, setOpened] = useState(tab === "evals");
  const [version, setVersion] = useState(0);

  useEffect(() => {
    const onHash = () => setTab(fromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    if (tab === "evals") setOpened(true);
  }, [tab]);

  const choose = (next: Tab) => {
    window.history.replaceState(null, "", next === "evals" ? "#evals" : window.location.pathname + window.location.search);
    setTab(next);
  };

  return (
    <div className="shell">
      <nav className="tabs" role="tablist" aria-label="Views">
        {TABS.map(({ id, label }) => (
          <button
            key={id}
            type="button"
            role="tab"
            id={`tab-${id}`}
            aria-selected={tab === id}
            aria-controls={`panel-${id}`}
            className={tab === id ? "tab selected" : "tab"}
            onClick={() => choose(id)}
          >
            {label}
          </button>
        ))}
        {tab === "evals" && (
          <button type="button" className="tab refresh" onClick={() => setVersion(version + 1)}>
            Refresh
          </button>
        )}
      </nav>
      {/* Both panels stay mounted, so a conversation keeps going while the dashboard is open. */}
      <div className="panel" role="tabpanel" id="panel-chat" aria-labelledby="tab-chat" hidden={tab !== "chat"}>
        <App />
      </div>
      <div className="panel" role="tabpanel" id="panel-evals" aria-labelledby="tab-evals" hidden={tab !== "evals"}>
        {opened && <iframe key={version} className="dashboard" title="Eval dashboard" src={`${DASHBOARD}?v=${version}`} />}
      </div>
    </div>
  );
}
