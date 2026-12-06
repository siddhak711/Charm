// Reporting a problem in the chat on screen: what went wrong and what the user wanted instead.
// Saved into the chat's trace, where the self-improvement loop reads it as a known problem.
import { useState } from "react";
import type { FormEvent } from "react";
import { reportIssue } from "../runtime";
import { Failure, Field } from "./vault";

export function ReportForm({ onDone }: { onDone: () => void }) {
  const [problem, setProblem] = useState("");
  const [wanted, setWanted] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function save(event: FormEvent) {
    event.preventDefault();
    setSaving(true);
    setError(null);
    try {
      await reportIssue(problem.trim(), wanted.trim());
      onDone();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
      setSaving(false);
    }
  }

  return (
    <form className="form" onSubmit={save} autoComplete="off">
      <div className="card-head">
        <strong>Report an issue</strong>
      </div>
      <p className="hint">About Charm's last reply in this chat. Charm doesn't see this; it's for improving Charm.</p>
      <Field label="What went wrong?">
        {(id) => <textarea id={id} className="text-input area" rows={3} value={problem} onChange={(e) => setProblem(e.target.value)} autoFocus />}
      </Field>
      <Field label="What did you want instead? (optional)">
        {(id) => <textarea id={id} className="text-input area" rows={3} value={wanted} onChange={(e) => setWanted(e.target.value)} />}
      </Field>
      <Failure error={error} />
      <div className="card-actions">
        <button type="submit" className="btn primary" disabled={!problem.trim() || saving}>
          {saving ? "Saving…" : "Save report"}
        </button>
      </div>
    </form>
  );
}
