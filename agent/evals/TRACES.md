# Trace format

A trace is one live conversation with Charm, written by the agent to `~/.charm/traces/<thread>.jsonl` (`CHARM_TRACES_DIR`; empty turns it off). The self-improvement loop reads traces as data: discover finds problems in them, rebuild turns a problem into a replay scenario, and the director exam grades the director against them. This file is the contract between the agent that writes traces and the tools that read them.

Every line is a JSON object with `at` (UTC, ISO 8601, seconds), `thread_id` and `type`. Lines are appended in order and never rewritten.

## Version 1 (today)

| type | fields | meaning |
| --- | --- | --- |
| `user` | `text` | a message from the user; starts a turn |
| `text` | `text` | the agent's reply text, one record per run of text |
| `tool` | `id`, `name`, `input` | a tool call; `input` is the arguments as text (JSON for most tools, the bare query for `web_search`) |
| `tool_result` | `id`, `output` | the result of the tool call with the same `id`, as text |
| `approval` | `id`, `name`, `input` | the agent paused for leave to run a tool |
| `secret_request` | `id`, `name`, `input`, ... | the agent asked for a secret through the vault form; the one-time token is never written |
| `decisions` | `decisions` | the user's answers to the paused approvals; resumes the turn |
| `error` | `message` | the turn failed |
| `report` | `problem`, `wanted` | the user reported a problem with the chat ("Report issue"); the agent never sees it. `wanted` may be empty |

## Version 2 (adds what a faithful replay needs)

A version 2 trace starts with a `session` record and writes one again whenever any of its fields change mid-thread (for example after a promote and restart). A reader takes the latest `session` record before a turn as that turn's starting state.

| type | fields | meaning |
| --- | --- | --- |
| `session` | `schema` (2), `harness_version` (string or null when the loop is off), `model`, `git_sha` (or null), `timezone` (IANA, e.g. `America/New_York`), `started_local` (ISO 8601 with offset), `tools` (names available to the agent), `memory` (object: path relative to the memory folder → text, at the moment the record is written) | the starting state |

Two optional additions to `session`: `memory` holds at most 200 KB of text, and `memory_omitted` (list of paths) appears when files were left out for size. Hidden files and non-text files are never in `memory`. The agent writes a `session` record at the start of each turn when its content, ignoring `started_local`, differs from the last one written since the agent started.

Version 2 also adds `args` to `tool` and `approval` records: the arguments as a JSON object (`{"query": "..."}` for `web_search`). `input` stays for readers of version 1.

A reader must accept both versions. A version 1 trace has no `session` record; tools that need one (rebuild, the director exam's end-to-end part) treat it as unreplayable and say so instead of guessing.

## Labels

A trace counts as "went wrong" for the director exam when it holds a `report` record, or when `evals/director/labels.jsonl` says so: one line per trace, `{"trace_id": "<file name without .jsonl>", "outcome": "right" | "wrong", "note": "..."}`. A label file entry wins over the presence or absence of a report.

## Privacy

Traces hold the user's own data (messages, email and calendar results, memory). They stay on this machine. Vault tokens are never written; secret values never reach the agent, so never reach a trace. Scenarios and director lessons built from traces live under `~/.charm` or the repo's git-ignored `evals/scenarios/` and `evals/director/` folders and are never committed.
