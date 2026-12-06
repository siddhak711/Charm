"""The director's corpus: recorded conversations (trace format version 2) with labels, split
into a learn set and an exam set. Imports: config.

The split is by a hash of the trace id, so a trace never changes sides. The exam set is for
grading only: nothing the director learns, and no example it is shown, may come from it.
"""

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

from ..config import Corpus, Recorded, Trace
from ..config import traces_dir as configured_traces_dir

_EVALS = Path(__file__).resolve().parents[2] / "evals"
LEARN_SHARE = 80  # Percent of traces that go to the learn set.


def traces_dir() -> Path:
    """Where the agent writes traces (CHARM_TRACES_DIR), unless the person names another."""
    return Path(os.environ.get("CHARM_TRACES_DIR") or "~/.charm/traces").expanduser()


def labels_path() -> Path:
    return _EVALS / "director" / "labels.jsonl"


def side_of(trace_id: str) -> str:
    """"learn" or "exam", fixed by the id alone."""
    return "learn" if int(hashlib.sha256(trace_id.encode()).hexdigest()[:8], 16) % 100 < LEARN_SHARE else "exam"


def _records(path: Path) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for line in path.read_text().splitlines():
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue  # A trace being written has a cut-off last line.
        if isinstance(record, dict):
            found.append(record)
    return found


def args_of(record: dict[str, Any]) -> dict[str, Any]:
    """A tool record's arguments: its "args", else its "input" as JSON, else {"query": input}."""
    if isinstance(record.get("args"), dict):
        return record["args"]
    try:
        parsed = json.loads(record.get("input", ""))
    except (json.JSONDecodeError, TypeError):
        return {"query": record.get("input", "")}
    return parsed if isinstance(parsed, dict) else {"query": record.get("input", "")}


def parse_trace(trace_id: str, records: list[dict[str, Any]]) -> tuple[Trace | None, bool, str]:
    """(trace, reported, note). trace is None for a version 1 trace: it has no session record,
    so it cannot be replayed faithfully."""
    session = next((r for r in records if r.get("type") == "session"), None)
    turns: list[dict[str, Any]] = []
    reported, note = False, ""
    for record in records:
        kind = record.get("type")
        steps = turns[-1]["steps"] if turns else None
        if kind == "user":
            turns.append({"user": str(record.get("text", "")), "steps": []})
        elif steps is None:
            if kind == "report":
                reported, note = True, f"{record.get('problem', '')} {record.get('wanted', '')}".strip()
        elif kind == "text":
            steps.append({"kind": "text", "text": str(record.get("text", ""))})
        elif kind in ("tool", "approval"):
            args = args_of(record)
            steps.append({"kind": "tool" if kind == "tool" else "approval", "id": record.get("id", ""), "name": record.get("name", ""), "input": json.dumps(args, ensure_ascii=False), "args": args, "output": None})
        elif kind == "tool_result":
            for step in steps:
                if step["kind"] == "tool" and step.get("id") == record.get("id"):
                    step["output"] = str(record.get("output", ""))
        elif kind == "decisions":
            waiting = [s for s in steps if s["kind"] == "approval" and "decision" not in s]
            for step, answer in zip(waiting, record.get("decisions") or []):
                step["decision"] = str(answer.get("decision") if isinstance(answer, dict) else answer)
        elif kind == "report":
            reported, note = True, f"{record.get('problem', '')} {record.get('wanted', '')}".strip()
    if session is None or not turns:
        return None, reported, note
    return Trace(trace_id=trace_id, session=session, turns=tuple(turns), label="wrong" if reported else "right", note=note), reported, note


def read_labels(path: Path) -> dict[str, dict[str, Any]]:
    labels: dict[str, dict[str, Any]] = {}
    if path.is_file():
        for record in _records(path):
            if record.get("outcome") in ("right", "wrong") and isinstance(record.get("trace_id"), str):
                labels[record["trace_id"]] = record
    return labels


def load_corpus(traces: Path | None = None, labels: Path | None = None) -> Corpus:
    """Every version 2 trace in the folder, labeled and split. A label file entry wins over a report."""
    folder = traces or traces_dir()
    given = read_labels(labels or labels_path())
    learn: list[Trace] = []
    exam: list[Trace] = []
    skipped = 0
    for path in sorted(folder.glob("*.jsonl")) if folder.is_dir() else []:
        trace, _, _ = parse_trace(path.stem, _records(path))
        if trace is None:
            skipped += 1
            continue
        if trace.trace_id in given:
            entry = given[trace.trace_id]
            trace = Trace(trace.trace_id, trace.session, trace.turns, entry["outcome"], str(entry.get("note", "")) or trace.note)
        (learn if side_of(trace.trace_id) == "learn" else exam).append(trace)
    return Corpus(learn=tuple(learn), exam=tuple(exam), skipped=skipped)


def calls_of(turns: tuple[Any, ...] | list[Any]) -> tuple[Recorded, ...]:
    """The tool calls that got an answer, in order."""
    return tuple(
        Recorded(name=str(s.get("name")), input=dict(s.get("args") or {}), output=str(s["output"]))
        for turn in turns
        for s in turn["steps"]
        if s["kind"] == "tool" and s.get("output") is not None
    )


def user_turns(trace: Trace) -> tuple[str, ...]:
    return tuple(turn["user"] for turn in trace.turns)


def _words(texts: tuple[str, ...]) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9']+", " ".join(texts).lower()) if len(w) > 2}


def without(pool: tuple[Trace, ...], trace_id: str) -> tuple[Trace, ...]:
    """The pool minus one chat. "live:<thread>" and the bare file name are the same chat."""
    own = trace_id.removeprefix("live:")
    return tuple(t for t in pool if not own or t.trace_id.removeprefix("live:") != own)


def similar(query: tuple[str, ...], pool: tuple[Trace, ...], k: int) -> tuple[Trace, ...]:
    """The k traces whose user messages share the most words with the query (Jaccard), best first."""
    wanted = _words(query)
    scored: list[tuple[float, str, Trace]] = []
    for trace in pool:
        theirs = _words(user_turns(trace))
        union = wanted | theirs
        scored.append((len(wanted & theirs) / len(union) if union else 0.0, trace.trace_id, trace))
    scored.sort(key=lambda s: (-s[0], s[1]))
    return tuple(t for score, _, t in scored[:k] if score > 0)


__all__ = ["LEARN_SHARE", "args_of", "calls_of", "labels_path", "load_corpus", "parse_trace", "read_labels", "side_of", "similar", "configured_traces_dir", "traces_dir", "user_turns", "without"]
