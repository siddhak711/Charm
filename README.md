# Charm

A minimal agent chat interface for testing.

```bash
npm install
```

```bash
npm run dev
```

That starts both the web app and the agent server. Needs [uv](https://docs.astral.sh/uv/) for the Python side.

## The agent

`agent/` is a Python agent built on LangChain [deepagents](https://docs.langchain.com/oss/python/deepagents/overview). It gets a virtual file system (in memory, never the real disk), subagents, and the custom tools in `agent/charm_agent/service/tools.py`. Conversations are kept in memory and reset when the server restarts.

## Connect Claude

Copy `.env.example` to `.env.local`, paste your Anthropic API key after `ANTHROPIC_API_KEY=`, and restart `npm run dev`. The key stays in the local dev server and is never sent to the browser or committed. With a key the app talks to the agent. Without one it uses a fake model. `VITE_PROVIDER` in `.env.local` picks between `agent`, `anthropic` (the bare model), and `mock`.

Works with `npm run dev` and `npm run preview` only: both run the local proxy that holds the key.

## Evals

`agent/charm_evals/` runs suites of tasks against the agent and scores them. Its vocabulary and design follow Anthropic's [Demystifying evals for AI agents](https://www.anthropic.com/research/demystifying-evals-for-ai-agents).

| Word | Meaning |
| --- | --- |
| task | One test: what the user says, plus how success is checked. |
| trial | One attempt at a task. Each trial is a fresh conversation with a fresh file system. |
| transcript | Everything the agent said and every tool call in a trial. |
| outcome | The agent's file system after the last turn. What it did, as opposed to what it said. |
| check | One pass or fail test of the transcript or the outcome. |
| suite | A file of tasks: `agent/evals/suites/<name>.jsonl`, one task per line. |

A task:

```json
{"id": "file-edit", "tags": ["file_operations"], "files": {"/todo.txt": "buy milk\n"}, "turns": ["Add buy bread to /todo.txt."], "checks": [{"type": "file_contains", "path": "/todo.txt", "value": "buy bread"}, {"type": "file_contains", "path": "/todo.txt", "value": "buy milk"}], "reference": {"answer": "Added.", "files": {"/todo.txt": "buy milk\nbuy bread\n"}}}
```

- `turns`: the user messages of one conversation.
- `files` (optional): files put in the agent's file system before the first turn.
- `checks`: all must pass, unless the task sets a `threshold`.
- `threshold` (optional, 0 to 1): the task passes when the weighted share of checks passed reaches it. Checks may then set `weight` (default 1) and `required` (the task fails if that check fails, whatever the share).
- `reference` (optional): a known-good `answer`, `tool_calls` and `files`. `validate` and `run` refuse a suite whose reference fails its own checks, which catches a broken or unsolvable task before any model call.
- An optional first line describes the suite: `{"suite": {"kind": "regression", "description": "..."}}`. `capability` (the default) is for tasks the agent still fails; `regression` is for tasks it must keep passing, and any failed trial there fails the run.

| Check | Arguments | Passes when |
| --- | --- | --- |
| `file_exists`, `file_absent` | `path` | the file is, or is not, in the outcome |
| `file_contains` | `path`, `value`, `ignore_case` (default true) | the file has the text |
| `file_equals` | `path`, `value` | the file is exactly the text, ignoring outer whitespace |
| `file_matches` | `path`, `pattern` | the pattern matches the file |
| `contains`, `not_contains` | `value`, `ignore_case` (default true) | the last reply has, or lacks, the text |
| `regex` | `pattern` | the pattern matches the last reply |
| `tool_called` | `name`, `min` (default 1), `max`, `input` | the tool was called that many times; `input` lists arguments that must be present, strings may use `*` |
| `tool_not_called` | `name` | the tool was never called |
| `tool_sequence` | `names` | the tools were called in that order |
| `max_tool_calls` | `value` | no more tool calls than that in total |
| `judge` | `rubric` | a second model reads the transcript and outcome and says the rubric is met |

Prefer outcome checks. An agent can say "done" without doing it, and can reach a right result by a route nobody predicted, so `tool_sequence` is for the rare task where the route itself matters. Write one `judge` check per quality being graded. A judge may answer "unknown"; that trial is then left unscored.

```bash
npm run eval -- run smoke --trials 3 --label baseline
```

```bash
npm run eval -- run smoke --trials 3 --label candidate --model anthropic:claude-sonnet-5-5
```

```bash
npm run eval -- compare baseline candidate
```

```bash
npm run eval -- report latest --failures
```

Other commands: `report [run] [--task id]`, `list`, `validate`, `run --resume <run>`. `run` also takes `--system-prompt-file`, `--task`, `--tag`, `--concurrency`, `--timeout`, `--min-score`. `--help` lists everything.

What a report shows:

- **score**: the mean of each task's pass rate, with a 95% interval from the spread across tasks. If every task has the same rate the interval comes from trial counts instead and says so.
- **credit**: partial credit, when it differs from the score.
- **pass@k** and **pass^k** (k = trials per task): the share of tasks that pass at least once, and that pass every time. Use the first when one success is enough, the second when users need it to work every time.
- Tokens, tool calls and time per trial.
- Warnings: a task at 0% over 3 or more trials (suspect the task before the agent), a capability suite at 95% or above (saturated: move its tasks to a regression suite and add harder ones), and any failure in a regression suite.

A trial that hits an API error, a timeout, or an undecided judge is an error, not a fail: it is left out of the score, the run is marked incomplete, and `--resume` redoes it. `compare` pairs the two runs task by task and says "no detectable difference" unless the interval excludes zero.

Each run is saved to `agent/evals/runs/<run id>/` (not committed): what was run (model, prompt, commit, suite hash), every transcript and outcome, token counts, and the summary. Read transcripts of failures before trusting a score: a fail should be the agent's fault, not the check's.

`CHARM_EVAL_JUDGE_MODEL` in `.env.local` picks the judge model. `npm run test:evals` tests the harness itself with a fake agent; it needs no key.

After cloning, enable the repo hooks:

```bash
git config core.hooksPath .githooks
```

Agent rules, layer order, and the file-claim system: see `AGENTS.md`.
