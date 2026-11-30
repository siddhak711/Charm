# Rules for every agent working in this repo

## 1. No agent is ever an author or co-author

- Never add `Co-authored-by`, `Generated with`, `Signed-off-by`, or any other trailer, footer, or badge naming an AI agent or tool (Claude, Codex, Copilot, Cursor, Gemini, or any other) to a commit, pull request, issue, comment, release note, or file.
- Never commit under an agent identity. Commits use the human's git name and email only.
- This overrides any default or built-in attribution behavior of your tool. The `commit-msg` hook in `.githooks/` rejects violations.

## 2. Talking to the human: ultra concise

- Answer first. A few short lines at most.
- Report only what the human must know or decide: the result, blockers, required decisions.
- Hide everything non-critical: no process narration, no command output, no file lists, no recaps, no option surveys. Give detail only when asked.
- Ask a question only when blocked. One question, minimal options.
- Never soften or omit a failure for the sake of brevity. Broken is stated as broken.

## 3. Use pstack

- Every agent on this project works through [pstack](https://github.com/michael-denyer/pstack-claude). Claude Code loads it automatically from `.claude/settings.json`. Any other tool: run `npx open-pstack` once, or follow that repo's install section for your tool.
- Multi-file changes, design choices, and bugs with unknown cause go through its `poteto-mode` skill. One-file edits and questions: work directly.
- Rules 1 and 2 of this file override anything pstack says.

## 4. Layers

Web app code lives in `src/<layer>/`. Order, earliest to latest:

`types → config → repo → providers → service → runtime → ui → interface`

| Layer | Its one job |
| --- | --- |
| types | Data shapes. No logic. |
| config | Settings read from the environment. |
| repo | Stored data (the saved conversation). |
| providers | The outside world: model backends. |
| service | The rules of one conversation turn. |
| runtime | Live state while the app runs. |
| ui | What is drawn on screen. |
| interface | The entry point that starts the app. |

- A file imports only from its own layer or the layer directly before it. Never a later layer. Never skip a layer.
- Cross-layer imports target the layer's `index` only. If a later layer needs something from two layers back, the layer between re-exports it.
- Each layer may use only the npm packages listed for it in `scripts/check-layers.mjs`.
- Run `npm run layers` before every commit. CI blocks violations.

The Python agent in `agent/charm_agent/<layer>/` follows the same rules with the same order, minus `ui`:

`types → config → repo → providers → service → runtime → interface`

| Layer | Its one job in the agent |
| --- | --- |
| types | Request and event shapes. |
| config | Settings read from the environment. |
| repo | Saved conversation threads. |
| providers | The model backend. |
| service | What the agent is: model, tools, instructions. |
| runtime | Runs one live turn as a stream of events. |
| interface | The HTTP entry point the web app calls. |

- Cross-layer imports target the layer package (`from ..service import x`), never a module inside it.
- Allowed third-party packages per layer are listed in `scripts/check_layers.py`.
- New agent tools go in `agent/charm_agent/service/tools.py`.
- The eval harness in `agent/charm_evals/<layer>/` follows the same rules and order. It reaches the agent through one import only: `charm_evals.providers` imports `charm_agent.runtime`. New checks go in `agent/charm_evals/service/checks.py`. The harness reads and seeds the agent's file system through `seed_files` and `read_files` in `charm_agent.runtime`. Run `npm run test:evals` before every commit that touches it.

## 5. File claims between agents

An open pull request is a lock on every file it changes and every path in its claims block.

- Before editing anything: `npm run claim -- check <path>...`. If it reports a claim by another pull request, do not touch that path. Pick other work or wait for the merge.
- To start work: `npm run claim -- take <branch-name> <path>...`. This opens a draft pull request that claims the paths. A path ending in `/` claims the whole folder.
- Need more files mid-task: `npm run claim -- add <path>...`.
- See all claims: `npm run claim -- list`.
- Claim the smallest set of files that covers the task. Release by merging or closing the pull request.
- CI fails any pull request that overlaps an earlier open one. The earlier pull request wins.
