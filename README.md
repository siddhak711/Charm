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

`agent/` is a Python agent built on LangChain [deepagents](https://docs.langchain.com/oss/python/deepagents/overview). It searches the web, and reads and writes files only inside one folder (`~/Charm Files` by default). Actions listed in `NEEDS_APPROVAL` in `agent/charm_agent/service/tools.py`, and file deletion, wait for an Approve click. Gmail works through Composio once `COMPOSIO_API_KEY` is set and you use the Connect Gmail button. LinkedIn works through the Connect LinkedIn button, which opens a browser window on this machine for you to sign in. It uses automated access that LinkedIn's rules prohibit, so it can get your account restricted, and it works for one local user only. Conversations are kept in memory and reset when the server restarts.

## Connect Claude

Copy `.env.example` to `.env.local`, paste your Anthropic API key after `ANTHROPIC_API_KEY=`, and restart `npm run dev`. The key stays in the local dev server and is never sent to the browser or committed. With a key the app talks to the agent. Without one it uses a fake model. `VITE_PROVIDER` in `.env.local` picks between `agent`, `anthropic` (the bare model), and `mock`.

Works with `npm run dev` and `npm run preview` only: both run the local proxy that holds the key.

## Evals

`agent/charm_evals/` runs suites of test cases against the agent and scores them. A suite is a file in `agent/evals/suites/`, one case per line:

```json
{"id": "time-tool", "tags": ["tools"], "turns": ["What is the current UTC time?"], "checks": [{"type": "tool_called", "name": "current_time"}]}
```

`turns` are the user messages of one conversation. A case passes when every check passes. Text checks grade the last turn's reply.

| Check | Arguments | Passes when |
| --- | --- | --- |
| `contains`, `not_contains` | `value`, `ignore_case` (default true) | the reply has, or lacks, the text |
| `regex` | `pattern` | the pattern matches the reply |
| `tool_called` | `name`, `min` (default 1), `max` | the tool was called that many times |
| `tool_not_called` | `name` | the tool was never called |
| `tool_sequence` | `names` | the tools were called in that order |
| `max_tool_calls` | `value` | no more tool calls than that in total |
| `judge` | `rubric` | a second model reads the transcript and says the rubric is met |

```bash
npm run eval -- run smoke --trials 3 --label baseline
```

```bash
npm run eval -- run smoke --trials 3 --label candidate --model anthropic:claude-sonnet-5-5
```

```bash
npm run eval -- compare baseline candidate
```

Other commands: `report [run] [--case id]`, `list`, `validate`, `run --resume <run>`. `run` also takes `--system-prompt-file`, `--case`, `--tag`, `--concurrency`, `--timeout`, `--min-score`. `--help` lists everything.

Each run is saved to `agent/evals/runs/<run id>/` (not committed): what was run (model, prompt, commit, suite hash), every transcript, token counts, and the summary. A trial that hits an API error or timeout is an error, not a fail: it is left out of the score, the run is marked incomplete, and `--resume` redoes it. The score is the mean of each case's pass rate, with a 95% interval from resampling cases. `compare` says "no detectable difference" unless that interval excludes zero.

`CHARM_EVAL_JUDGE_MODEL` in `.env.local` picks the judge model. `npm run test:evals` tests the harness itself with a fake agent; it needs no key.

After cloning, enable the repo hooks:

```bash
git config core.hooksPath .githooks
```

Agent rules, layer order, and the file-claim system: see `AGENTS.md`.
