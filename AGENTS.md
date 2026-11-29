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
