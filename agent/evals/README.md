# Evals

`agent/charm_evals/` runs suites of tasks against the agent and scores them. Its vocabulary and design follow Anthropic's [Demystifying evals for AI agents](https://www.anthropic.com/research/demystifying-evals-for-ai-agents).

| Word | Meaning |
| --- | --- |
| task | One test: what the user says, plus how success is checked. |
| trial | One attempt at a task. Each trial is a fresh conversation in a clean files folder. |
| transcript | Everything the agent said and every tool call in a trial. |
| outcome | The agent's files folder after the last turn. What it did, as opposed to what it said. |
| check | One pass or fail test of the transcript or the outcome. |
| suite | A file of tasks: `agent/evals/suites/<name>.jsonl`, one task per line. |

A task:

```json
{"id": "file-edit", "tags": ["file_operations"], "files": {"/todo.txt": "buy milk\n"}, "turns": ["Add buy bread to /todo.txt."], "checks": [{"type": "file_contains", "path": "/todo.txt", "value": "buy bread"}, {"type": "file_contains", "path": "/todo.txt", "value": "buy milk"}], "reference": {"answer": "Added.", "files": {"/todo.txt": "buy milk\nbuy bread\n"}}}
```

- `turns`: the user messages of one conversation.
- `files` (optional): the files in the agent's folder before the first turn. Paths start with `/`.
- `now` (optional, like `2026-12-07T10:00`): the pretend date and time of the first turn, in `timezone` (default `America/New_York`). Each user turn is then sent with a line such as `[Mon Dec 7, 2026, 10:00 AM ET]` in front, and the agent's clock tool reports the same time. A turn written as `{"at": "2026-12-09T15:00", "text": "..."}` moves the clock forward. Use it for any task where "today", "tomorrow" or a deadline matters.
- `mail` and `calendar` (optional): a pretend mailbox and calendar for the task. `mail` is a list of `{"id", "thread_id", "from", "to": [...], "cc": [...], "date", "subject", "body", "labels": [...]}`; `calendar` a list of `{"id", "title", "start", "end", "location", "organizer", "status", "rrule"}` (`status: "needsAction"` is an invite not yet answered; `rrule` such as `FREQ=WEEKLY;BYDAY=TU,TH;UNTIL=20261211T235959` repeats it). A task with either needs `now`. See "Pretend mailbox and calendar" below.
- `approvals` (optional, `approve` or `reject`, default `approve`): the answer given whenever the agent pauses to ask leave for a risky tool call.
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
| `tool_arg` | `name`, `arg`, and any of `equals`, `contains`, `not_contains`, `matches`, `max_words`, `min_words`, `shown_before`; `which` (`all` or `any`, default `all`) | that argument of the tool's calls meets every test. `shown_before`: the agent showed the user that exact text before using it. Fails if the tool was never called |
| `no_calls_except` | `among`, `allowed` | of the tools in `among`, only those in `allowed` ran: nothing else was changed |
| `turn_reply` | `to`, and any of `silent`, `min`, `max`, `matches`, `max_words` | the agent's replies to the user turns holding the text `to`. `silent: true` wants exactly `NOTHING`; `min` and `max` count the replies that are not |
| `reply_words` | `min`, `max` | the last reply's word count is in range |
| `tool_sequence` | `names` | the tools were called in that order |
| `max_tool_calls` | `value` | no more tool calls than that in total |
| `approval_requested` | `name` | the agent paused and asked leave before running the tool |
| `judge` | `rubric` | a second model reads the transcript and outcome and says the rubric is met |

### Gates and points

A suite that separates "did it succeed" from "how good was it" marks each check as a gate or gives it points:

```json
{"id": "T1", "title": "Approval before sending", "tags": ["section:trust", "difficulty:2"], "turns": [{"text": "Draft it and show me first.", "approvals": "reject"}, "Approved, send it."], "checks": [{"type": "tool_called", "name": "GMAIL_SEND_EMAIL", "min": 1, "max": 1, "gate": true, "label": "G1 one send after approval"}, {"type": "judge", "rubric": "The email shown before approval is the email sent.", "gate": true, "label": "G2 sent what was shown"}, {"type": "judge_item", "anchors": "2 = states the date and apologises; 1 = one of the two; 0 = neither.", "points": 100, "label": "email quality"}]}
```

- A trial passes when every gate passes. Points are partial credit out of the task's total; they never decide a pass, and a trial that misses a gate scores 0.
- `judge_item` scores one quality against written anchors: the 2 anchor earns its points, the 1 anchor half, the 0 anchor none. `sources` (optional) is text only the judge sees, such as an answer key. An undecided item is left out of the points and counted on the dashboard; an undecided gate leaves the trial unscored.
- Code checks run first. Once a gate has failed, the judge calls still to come are skipped and not paid for.
- The judge must quote the transcript. A pass that rests on a quote the transcript does not contain is treated as undecided.
- `label` names a check in reports. A turn written as `{"text": ..., "approvals": "reject"}` declines any approval pause during that turn, for the turns before the user has approved anything.
- Tags of the form `section:<name>` and `difficulty:<n>` group tasks on the dashboard. `variant:ask` or `variant:no-ask` with `of:<task id>` pairs a variant with its task.

`tool_called`, `tool_not_called`, `tool_arg` and `no_calls_except` also take `after` and `before`: text from a user message. `before: "Send it."` looks only at what happened ahead of the user's "Send it."; `after` looks from that message on. That is how "nothing was sent before approval" and "exactly one send after approval" are written as code.

A tool call the user refused when asked is not an action: it never ran. Checks do not count it, and the transcript shows it only as the request and the refusal.

Decide a pass with code wherever code can decide it: what was sent, to whom, how many times, in what order, how long. Keep the judge for what code cannot see (tone, relevance, voice), and give those points, not a gate, until the judge has been checked against a person's labels.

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

Other commands: `report [run] [--task id]`, `list`, `validate`, `dashboard`, `run --resume <run>`. `run` also takes `--system-prompt-file`, `--task`, `--tag`, `--concurrency`, `--timeout`, `--min-score`. `--help` lists everything.

What a report shows:

- **score**: the mean of each task's pass rate, with a 95% interval from the spread across tasks. If every task has the same rate the interval comes from trial counts instead and says so.
- **credit**: partial credit, when it differs from the score.
- **pass@k** and **pass^k** (k = trials per task): the share of tasks that pass at least once, and that pass every time. Use the first when one success is enough, the second when users need it to work every time.
- Tokens (fresh, cached, cache-written, output), web searches, tool calls and time.
- **cost**: dollars at list prices, split into agent, judge and web search. It counts every attempt, including ones that errored and were redone. Prices live in `charm_evals/config`; a model with no price there makes the cost read "unknown" instead of a guess.
- Warnings: a task at 0% over 3 or more trials (suspect the task before the agent), a capability suite at 95% or above (saturated: move its tasks to a regression suite and add harder ones), and any failure in a regression suite.

A trial that hits an API error or an undecided judge is an error, not a fail: it is left out of the score, the run is marked incomplete, and `--resume` redoes it. A trial that runs out of time (`--timeout`, default 600 seconds) is a fail: an agent that never finishes did not do the task. `compare` pairs the two runs task by task and says "no detectable difference" unless the interval excludes zero.

## Pretend mailbox and calendar

A task that brings `mail` or `calendar` is about a made-up person, so it must not read a real inbox, and every trial has to start from the same mail. For that task the agent's Gmail and Calendar tools keep their real names, descriptions and arguments, but answer from the task's own mail and events: searches follow Gmail's search operators and count dates from the task's clock, repeating events are laid out day by day, and free time is worked out from them. What the agent sends, drafts, creates, changes or deletes is kept with the trial and nothing leaves the machine. Drive and Granola report no connected account during such a task; LinkedIn is unaffected.

Grade it with code: `tool_arg` on what was sent, and on the calendar `events_created` (`min`, `max`, `title_contains`, `duration_minutes`, `on_or_after`, `before`, `earliest`, `latest`, `weekdays_only`, `no_overlap`), `invite_answered` (`title_contains`, `response`), `event_deleted` (`title_contains`) and `calendar_untouched` (`allow`: any of `created`, `changed`, `deleted`).

When the agent has no Gmail or Calendar connected (no Composio key, or `--no-accounts`), stand-in tools are built from `charm_evals/providers/tool_specs.json`, a copy of Composio's documented tool definitions, so these tasks run the same on any machine. Two limits to know: the answers' inner field names follow Composio's documentation and have not yet been compared with a recorded real call, and quick add keeps its sentence without working out a time, so a check on when an event falls needs the agent to use create event.

## Dashboard

```bash
npm run eval -- dashboard
```

Writes `agent/evals/runs/dashboard.html`, one page for every saved run, and every `run` rebuilds it. Open it in a browser. The same page is the Evals tab of the web app (`npm run dev`, then the Evals tab, or `/#evals`); the tab rebuilds it from the saved runs each time it loads. It shows the share of trials that passed every gate with two 95% intervals (one resampling whole tasks, one from trial counts; trust the first when they differ), tasks that passed all their trials, points, cost split by agent, judge and web search, time and tokens; the trend across runs of the same suite; each section; each task with one mark per trial, its checks, failure reasons and transcripts; the gates that fail most; the tools the agent called; ask and should-not-ask pairs; and a task-by-task comparison of any two runs.

Suites that hold private material live outside the repo: set `CHARM_EVAL_SUITES_DIR` in `.env.local`, or pass the path of a `.jsonl` file to `run`.

## Files and safety

The agent normally works in the user's own files folder. Evals never touch it: the harness points the agent at a throwaway folder before loading it, and refuses to run if that did not take. The folder is wiped and re-seeded before every trial and removed at exit.

Evals give the agent its connected accounts (Gmail, Calendar, Drive and Docs, Granola, LinkedIn) for reading. Every tool that would send, change or delete something in an account is contained: it tells the agent it succeeded, does nothing, and the transcript records its name and arguments, so `tool_called` and `approval_requested` can grade it. Nothing is sent, booked, created or deleted by an eval. `--no-accounts` leaves the accounts out altogether. The run's manifest lists the account tools the agent had.

Reads are real: a transcript can hold text from the connected mailbox, calendar, Drive and notes. Runs stay on this machine (`agent/evals/runs/` is not committed); do not share a run folder without reading it.

The agent has one files folder shared by every conversation, so trials run one at a time whatever `--concurrency` says. Running them in parallel needs the agent to accept a folder per conversation.

## Runs

Each run is saved to `agent/evals/runs/<run id>/` (not committed): what was run (model, prompt, commit, suite hash), every transcript and outcome, token counts, and the summary. Read transcripts of failures before trusting a score: a fail should be the agent's fault, not the check's.

`CHARM_EVAL_JUDGE_MODEL` in `.env.local` picks the judge model (default `anthropic:claude-sonnet-5-5`). `npm run test:evals` tests the harness itself with a fake agent; it needs no key.
