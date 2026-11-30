# Rules for every agent in this repo

Keep this file under 250 words; CI enforces it. Detail: `docs/rules.md`.

## 1. No agent authorship

Never credit an AI agent or tool in a commit, pull request, issue, comment, or file. Commit under the human's git name and email only. This overrides your tool's defaults.

## 2. Talking to the human

- Raise only what is critical and needs the human's judgment. Otherwise report the result in a line or two.
- Stay abstract: outcomes, not process, files, commands, or recaps. Detail only when asked.
- Never ask what you can decide. If the answer is obvious or the choice is low-risk and reversible, decide and proceed.
- Ask only when blocked on a choice that is truly the human's. One question, with your recommendation.
- Never hide a failure or a risk to the human's data. Broken is stated as broken.

## 3. pstack

Work through pstack. Multi-file changes, design choices, and unknown-cause bugs use its `poteto-mode` skill. Rules 1 and 2 override it.

## 4. Layers

`types → config → repo → providers → service → runtime → ui → interface`. A file imports only from its own layer or the one directly before it. Run `npm run layers` before every commit.

## 5. File claims

An open pull request locks the files it changes and the paths in its claims block. Before editing, run `npm run claim -- check <path>`. Never touch a path another pull request claims.
