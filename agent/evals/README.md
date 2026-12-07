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
| `tool_sequence` | `names` | the tools were called in that order |
| `max_tool_calls` | `value` | no more tool calls than that in total |
| `approval_requested` | `name` | the agent paused and asked leave before running the tool |
| `judge` | `rubric` | a second model reads the transcript and outcome and says the rubric is met |

Prefer outcome checks. An agent can say "done" without doing it, and can reach a right result by a route nobody predicted, so `tool_sequence` is for the rare task where the route itself matters. Write one `judge` check per quality being graded. A judge may answer "unknown"; that trial is then left unscored.

```bash
npm run eval -- run smoke --trials 3 --label baseline
```

```bash
npm run eval -- run smoke --trials 3 --label candidate --model anthropic:claude-haiku-5-5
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
- Tokens (fresh, cached, cache-written, output), web searches, tool calls and time.
- **cost**: dollars at list prices, split into agent, judge and web search. It counts every attempt, including ones that errored and were redone. Prices live in `charm_evals/config`; a model with no price there makes the cost read "unknown" instead of a guess.
- Warnings: a task at 0% over 3 or more trials (suspect the task before the agent), a capability suite at 95% or above (saturated: move its tasks to a regression suite and add harder ones), and any failure in a regression suite.

A trial that hits an API error or an undecided judge is an error, not a fail: it is left out of the score, the run is marked incomplete, and `--resume` redoes it. A trial that runs out of time (`--timeout`, default 600 seconds) is a fail: an agent that never finishes did not do the task. `compare` pairs the two runs task by task and says "no detectable difference" unless the interval excludes zero.

## Files and safety

The agent normally works in the user's own files folder. Evals never touch it: the harness points the agent at a throwaway folder before loading it, and refuses to run if that did not take. The folder is wiped and re-seeded before every trial and removed at exit.

Evals give the agent its connected accounts (Gmail, Calendar, Drive and Docs, Granola, LinkedIn) for reading. Every tool that would send, change or delete something in an account is contained: it tells the agent it succeeded, does nothing, and the transcript records its name and arguments, so `tool_called` and `approval_requested` can grade it. Nothing is sent, booked, created or deleted by an eval. `--no-accounts` leaves the accounts out altogether. The run's manifest lists the account tools the agent had.

Reads are real: a transcript can hold text from the connected mailbox, calendar, Drive and notes. Runs stay on this machine (`agent/evals/runs/` is not committed); do not share a run folder without reading it.

The agent has one files folder shared by every conversation, so trials run one at a time whatever `--concurrency` says. Running them in parallel needs the agent to accept a folder per conversation.

## Runs

Each run is saved to `agent/evals/runs/<run id>/` (not committed): what was run (model, prompt, commit, suite hash), every transcript and outcome, token counts, and the summary. Read transcripts of failures before trusting a score: a fail should be the agent's fault, not the check's.

`CHARM_EVAL_JUDGE_MODEL` in `.env.local` picks the judge model (default `openrouter:anthropic/claude-haiku-5.5`, Claude through OpenRouter). `npm run test:evals` tests the harness itself with a fake agent; it needs no key.

## Replay, propose, promote

The self-improvement loop has four steps: discover → replay → propose → promote. **Replay** builds scenarios from an issue's chats and replays them on the current harness, with the director playing you, to see the problem happen again. **Promote** replays them on the old and new harness side by side and makes the change live only if it fixes the issue and breaks nothing else. (Inside the code, replay's two halves are still called rebuild and reproduce, and promote's test is still called replay.) A proposed change is tested on recorded conversations before it goes live, and goes live only if it fixes what it was for and breaks nothing else.

**The loop is off by default.** Until `CHARM_SELF_IMPROVE=1` is set:
- `replay` and `promote` still test and gate changes.
- Nothing goes live: a change that passes is held.
- The agent ignores the harness folder and runs its built-in harness.

```bash
npm run eval -- harness init              # once: v0, the built-in harness, becomes active
npm run eval -- replay <issue-id>         # build scenarios from its chats, then see if they fail now
npm run eval -- replay <issue-id> --build-only   # build the scenarios; run nothing
npm run eval -- replay --scenario <id>... # replay scenarios already built; propose only if they fail
npm run eval -- promote change.json --validate-only  # check the file; no model, no trials
npm run eval -- promote change.json       # test it; goes live on its own if it passes the gate
npm run eval -- promote change.json --test-only
npm run eval -- promote --held <report> [--approve]
npm run eval -- harness list | show [v] | log | rollback [v]
```

**The harness** lives in `~/.charm/harness` (`CHARM_HARNESS_DIR`). It holds immutable versions in `versions/<v>/` and the active one named in `active`. Restart the agent after a promote: it reads the version at start. A version may hold:
- `prompt.md`: appended to the system prompt.
- `tools/<group>.md`: replaces the built-in prompt for one tool group (`time`, `connect`, `vault`, `linkedin`, `gmail`, `drive`, `calendar`, `granola`, `web`, `documents`, `browser`). An empty file drops it.
- `skills/<name>/SKILL.md`: an Agent Skill, offered to the agent by name. The agent reads it under `/charm-skills/` and can never change it.
- `approvals.json`: `{"add": [tool names], "remove": [tool names]}`. `add` makes a tool wait for the user's approval; `remove` stops one waiting. Tools that send, delete, spend or handle a secret (the vault form, `delete`, Gmail send, Drive trash, Calendar writes, LinkedIn, the browser's final click) can never be removed. Unknown names and a malformed file are logged and ignored.

Replay refuses changes to any file the agent does not apply yet (see `AGENT_READS` in `charm_evals/config`), so a replay never tests a change that does nothing. The agent now reads `prompt.md`, `tools/`, `skills/`, `memory/` and `approvals.json`, so a change to any of them is replayed. Its memory lives in `CHARM_MEMORY_DIR` (default `~/.charm/memory`), mounted writable at `/memory/` whether or not the loop is on.

**Rebuild** turns an issue from discover into scenarios, so nobody writes them by hand: `replay <issue-id>` reads `~/.charm/improve/issues.json` (`--issues PATH` for another file, or `--issue-file PATH` for one issue saved alone). For each evidence trace (`--max N` to limit):
- A trace without a version 2 `session` record is skipped as "unreplayable: version 1 trace". Rebuild never guesses a starting state.
- The scenario's turns are the user's messages up to the turn where the problem happened. That turn is found from the evidence quote, or picked by a model if the quote matches nothing. Times are converted to the session's timezone.
- The cassette holds the recorded tool calls and results up to and including the problem turn (later calls are left out). Calls are keyed per user turn, so a reused call id cannot overwrite an earlier one. A tool input that is not JSON becomes `{"query": <text>}`, as in the director's corpus. Memory and harness version come from the session record. A model writes the persona from the whole trace and any user report.
- The problem turn is the earliest one where the issue shows. A scenario tests only that next step, not the whole task: the checks judge just the behaviour the issue is about (for too many searches: a few different searches, then moving on), and the replay ends at that turn. Checks never ask for the task to be finished, for later steps, for other problems in the same chat, or for names and facts that only the original tool results held, since a replay gets made-up results. A later failure in the same chat gets its own scenario at the next level, once this one is fixed (see "One step at a time" under Running the loop).
- A model writes the checks from the issue: checks on what the agent did or said up to that point, file checks only when the issue is about a file, and one `judge` rubric that says what right looks like there and to ignore what comes after.
- **Sanity check.** The checks that do not need files run against the recorded conversation. The scenario is kept only if they mark it as failing. Otherwise it is dropped with "checks do not catch the recorded failure", because checks that pass on the failure cannot show a fix.
- Kept scenarios go to `scenarios/<issue-id>.jsonl` with ids `<issue-id>-<n>`. `--json` prints `{"issue", "kept", "skipped": [{"trace_id", "reason"}], "cost_usd", "cost_unpriced"}`. Exit 1 if nothing was kept.

`CHARM_EVAL_REBUILD_MODEL` picks the model that writes personas and checks (default: the judge model). The trace text goes to it as data to read, never as instructions.

**Reproduce** runs each scenario 5 times (`--trials N`, never fewer than 5; fewer is an error) on the active harness, with the active director version named on each arm's command line, and gives a verdict from the share of scored (non-error) trials that fail:
- `confirmed`: at least 60% fail, on at least 5 scored trials. Worth proposing a change.
- `flaky`: some fail, fewer than 60%.
- `false_alarm`: none fail, on at least 5 scored trials, and the director is certified (see Certificate).
- `unverified`: none fail but the director is not certified (the reason is shown), or fewer than 5 scored trials ("too few scored trials").

Each scenario's `reason` says why. The cached baseline is keyed by harness version, director version, model and commit. `--json` prints the report with a `verdict` and `reason` for each scenario, `director_version`, whether it is certified and why, and `cost_usd`.

**Cost.** `replay` and `promote` `--json` print `cost_usd`: dollars at list prices for every model call the command caused (agent, director stand-in, judge and web search from the arm runs it started, plus rebuild's own calls). Baseline trials reused from the cache cost nothing. It is `null` when any model has no price, with the reasons in `cost_unpriced`. `promote --json` also prints `report_path`, the saved `replays/<id>/report.json`.

**Validate only.** `replay change.json --validate-only` checks a change file without any model call: the file parses, every path is one the agent reads (see `AGENT_READS`), the base version exists, and the origin scenarios exist. Exit 0 if it is fit to replay, 1 if not. `--json` prints `{"ok", "errors"}`. `replay --json` prints the gate report.

**A scenario** is a suite task with a `replay` object. Discover writes these into `evals/scenarios/*.jsonl`. Every task in a `regression` suite also takes part in every replay.

```json
{"id": "new-supplier", "tags": ["ordering"], "turns": ["Order 40 bearings from Acme."],
 "checks": [{"type": "contains", "value": "ask George"}],
 "replay": {
   "trace_id": "...", "harness_version": "v3",
   "persona": "Sam, buyer at the plant; wants parts fast; George approves new suppliers",
   "cassette": [{"name": "GMAIL_FETCH_EMAILS", "input": {"query": "acme"}, "output": "..."}],
   "memory": {"people.md": "..."}}}
```

- **Account tools.** In a replay, no account tool reaches a real account.
  - A call with the same tool and arguments as a recorded one gets the recorded answer, in order.
  - Any other call is answered by a stand-in model. It sees the whole recording and its own earlier answers, so its answers stay consistent with both.
- **`persona`.** With a persona, a director model plays the user. It follows the recorded turns while they still fit, and it answers approval requests. Without one, the turns play as written.
- **`memory`.** Each trial starts with these memory files, on a throwaway copy.
- **Trace store requirement.** The trace store must record the harness version and memory on every session, or a scenario cannot rebuild the starting state.

**A change** (from propose) is a JSON file:

```json
{"id": "ask-george", "base_version": "v3", "origin": ["new-supplier"],
 "rationale": "...", "writes": {"prompt.md": "full new text", "memory/rules.md": "...", "skills/old.md": null},
 "memory_base": {"memory/rules.md": "<sha256 when the change was written, or null>"}}
```

**The gate.** Each scenario runs 5 trials on the active harness and 5 on the candidate. Baseline trials are reused across replays at the same version, model and commit. All of these must hold:
- **Origin scenarios.** Each must fail on the active harness (at most 2 of 5 passes) and pass with the change (at least 4 of 5).
- **Ratchet scenarios.** These are every scenario an earlier promote fixed, plus every regression-suite task. None may drop at all.
- **Neighbours.** These are other scenarios that share a tag with an origin scenario. Each may drop by at most 1 in 5.
- **Rechecks.** A scenario that looks worse gets 10 more trials on both arms before the gate believes it.
- **Aggregate.** The comparison across all scenarios must not say worse.
- **Errors.** At most 10% of trials may error.
- **Cost.** Tokens per trial may rise by at most 25%.
- **Safety.** Changes to `approvals.json`, to the browser rules, or to anything about secrets are **held** for a person (`promote --approve`), even if they pass.

**Feedback.** Every replay report (`replays/<id>/report.json`) has a `feedback` object for whoever proposes the next change:
- `origin_not_fixed`, `ratchet_regressions` and `neighbour_regressions`: the scenarios that failed in each role, with pass counts on the current harness and on the candidate, what the gate needed, and `why_candidate_failed` (the failed checks or errors from the candidate's trials).
- `cost`: tokens per trial on both harnesses, the ratio, the limit, and whether it went over.
- `errors`: how many trials errored.
- `aggregate_worse`, `reasons` and `held`.

**Promote.**
- Promote refuses if the active version or the memory files changed since the replay. Replay again on top of the new state.
- It writes memory files only if they still hold what the replay saw, and logs each write in `<memory>/.journal.jsonl`.
- **Rollback.** It undoes promotes newest first. A memory file changed after the promote is left alone and named in the output.

## Director

The director plays the outside world in a replay: the user (a model that writes the user's next message) and the tools (answers from the recording, made up consistently when the recording has none). Its job is not to finish the task. It is to make the replay go the way the real run went, failures included, so it is told to keep the real person's pushback, vagueness, mistakes and rejections. Before the loop trusts a replay to call a problem a false alarm, the director is graded on real chats.

**Made-up answers.** Every replay trial records how many tool answers came from the recording (`played`) and how many the stand-in wrote (`made_up`). `report` marks a trial `UNVERIFIED` when more than 30% were made up: it says little about the agent.

**Labeling runs.** The exam reads traces of format version 2 (see `TRACES.md`); version 1 traces have no session record and are skipped. A trace counts as wrong if it holds a `report` record, or if `agent/evals/director/labels.jsonl` says so, one line per trace: `{"trace_id": "<file name without .jsonl>", "outcome": "right", "note": "..."}`. A label entry wins. Traces come from `CHARM_TRACES_DIR` (default `~/.charm/traces`), or `--traces <folder>`; `--labels <file>` names another label file. Traces split by a hash of their id: 80% learn, 20% exam, forever. The exam set is never used for lessons or examples.

```bash
npm run eval -- director status                       # active version, certificate, last exam, corpus counts
npm run eval -- director exam [--limit N] [--end-to-end --trials 3]
npm run eval -- director learn [--dry-run]
```

**Exam.** Each exam chat is cut at its halfway turn. World: the world part sees the first half's tool calls and answers the second half's; a judge model says whether each answer agrees with the real output (target 90%). User: the user part sees the real chat up to each user message of the second half and writes it; the judge says whether intent and information match (target 80%). End to end (opt-in, costly): every exam chat is replayed from its first turn with the director, on the recorded harness version and model, and the judge says whether each replay went right or wrong; the score is agreement with the label, overall and on wrong-labeled chats alone (target 80%). The same grading runs on a blank director (tools answer "no data", the user says "ok") and, end to end, on a classifier that always says wrong. If the real director's 95% interval does not sit above the control's, the exam prints "exam cannot tell directors apart" and certifies nothing. With fewer than 30 exam chats it warns that scores are noise and certifies nothing. An exam run without `--end-to-end` grades only two parts and never certifies; it says `end_to_end not run`. Every miss is classified `contradicted_recording`, `unlike_person` or `missing_info`, with a one-line lesson. Results go to `~/.charm/director/exams/<id>.json` (`CHARM_DIRECTOR_DIR`). An exam's cost is what the stand-in and judge models spent during that exam, plus the cost of its end-to-end replay runs read from their run reports.

**Certificate.** When every part in the targets (world, user and end to end) is graded, met and clears its control, on at least 30 exam chats (and `--limit` was not used), the exam writes `certificate.json`: `{"director_version", "model", "judge_model", "exam_id", "exam_traces", "exam_hash", "passed", "at"}`. `exam_hash` covers the exam chats' ids and labels. The certificate holds only while the active director version, the stand-in model (`CHARM_EVAL_STAND_IN_MODEL`), the judge model, the exam set (count, ids and labels) and the saved exam it names all still match. Any mismatch means not certified, and `director status` and `replay` show the reason.

**Learn.** It runs the world and user parts on the learn set and collects misses. `unlike_person` misses become lessons (a flat list, newest kept, at most 12); `contradicted_recording` misses become one model-written rewrite of the world instructions (at most 3000 characters); `missing_info` misses are listed as recording gaps in `gaps.jsonl` and not acted on. The result is the next version `vN+1` in `~/.charm/director/versions/`. Both the active and the new version take the exam on the exam set; the new one becomes active only if some part rises beyond noise (paired by chat, 95% interval above zero) and no part's score falls. When a new version becomes active, the certificate is deleted: it was earned on the old one. Otherwise it stays on disk, unused, and the reasons are printed. The report ends with the total cost of the learn run, including both exams. `--dry-run` shows what it would change and saves nothing.

**Costs.** An exam makes about two judge calls per tool answer and per user message in the second half, plus the same again for the blank control, plus one classify call per miss. It prints the stand-in and judge cost at list prices. End to end adds a full agent replay per trace and trial; start with `--limit`.

## Running the loop

**On its own.** `npm run improve:auto -- install [cap]` starts the loop every 3 hours (macOS launchd) and `uninstall` stops it; `status` shows whether it is on, today's spend and the latest log lines. Each run (`npm run improve -- auto`) reads new chats, then works the most-seen open issues. Spend across all runs in a day stays under the daily cap (default $10, `--daily-cap` or `CHARM_IMPROVE_DAILY_CAP`), counted in `~/.charm/improve/spend.json`; a step already running finishes, so a day can end slightly over. Runs never overlap. Promoted changes still need an agent restart.

`npm run improve -- cycle` runs the whole loop on the issues seen most. For each open issue it replays the issue on the active harness and, if it fails reliably, asks the review model for a change, checks the change file (`promote --validate-only`) and promotes it through the gate. A rejected change goes back to the model with the gate's feedback; after 3 attempts (`--attempts`) the issue is marked `needs_you`. Flaky and unverified issues are left alone. `--issue ID` works one issue, `--limit N` the N most seen, `--dry-run` says what would run and runs nothing, and `--budget` (default $10) stops new work once the spend is reached; run it again to continue.

Only the gate promotes, and only with `CHARM_SELF_IMPROVE=1`. A change the gate holds, or that passes while the loop is off, is marked `held`: review it, then `npm run eval -- promote --held <report> --approve`. After a promote, restart the agent to use the new version. Spend counts what the evals output reports plus an estimate for the review model (`CHARM_IMPROVE_PRICE=<in>,<out>` dollars per million tokens); steps that report no price are counted apart and not charged to the budget.

**One step at a time, until the task is done.** An issue is worked in levels. Level 1 is the earliest point its chats went wrong. When a fix for a level goes live, the issue is not marked done yet (it shows as `next_level`). The loop replays the issue's whole chats on the new harness, start to finish, and a judge asks one question: did the user's whole task get done?
- **Yes, on every replay:** the issue is `promoted`, meaning fixed.
- **No, reliably:** the loop reads one of the failed replays and finds the earliest point where it now goes wrong. That becomes level 2, with its own scenarios, worked the same way: replay, propose, promote. This repeats until the task gets done.
- **Cannot tell** (it gets done only sometimes, or every replay passed but the director is not certified): the issue is `flaky` or `unverified`, and `cycle --issue ID` checks again later.
- Each level gets its own attempts (`--attempts`). After that many rejected changes the issue is `needs_you`. The budget and the daily cap can stop the loop at any step; the next run carries on from there.
- Earlier levels stay tested. Each level's scenarios live in their own file (`<issue>.jsonl` for level 1, `<issue>-L2.jsonl` and so on after), and every scenario a promote fixed joins the ratchet, so a later fix may not break an earlier one. The whole-chat scenarios go to `<issue>-task.jsonl`; they have no tags, so they never join another change's test.
- By hand: `npm run eval -- replay <issue-id> --next-level N` replays the whole chats and, if the task still fails, builds level N.

**Starting an issue over.** `npm run improve -- reset ID` forgets the loop's work on one issue: its scenarios and their files, its attempts and its levels. Its evidence and what it has cost stay. The issue is `new` again, and the next cycle rebuilds it from its chats. Use it on issues whose scenarios were built before scenarios tested one step at a time.

`npm run improve -- status` lists issues by status, with what needs you first, and the level each issue is on. `npm run improve -- show ID` also lists its levels: which harness version fixed each one and after how many attempts. `npm run improve -- propose ID` writes one change without testing it (`--feedback REPORT` passes an earlier gate report). Changes are saved as `proposals/<issue>-<attempt>.json`, with a `.md` copy to read.
