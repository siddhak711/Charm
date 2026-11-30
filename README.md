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

`agent/` is a Python agent built on LangChain [deepagents](https://docs.langchain.com/oss/python/deepagents/overview). It searches the web, and reads and writes files only inside one folder (`~/Charm Files` by default). Actions listed in `NEEDS_APPROVAL` in `agent/charm_agent/service/tools.py`, and file deletion, wait for an Approve click. Gmail works through Composio once `COMPOSIO_API_KEY` is set and you use the Connect Gmail button. Google Drive (with Docs) and Google Calendar load the same way; the web app has no Connect buttons for them yet (`POST /connections/drive` and `/connections/calendar` return the sign-in link). LinkedIn works through the Connect LinkedIn button, which opens a browser window on this machine for you to sign in. It uses automated access that LinkedIn's rules prohibit, so it can get your account restricted, and it works for one local user only. Conversations are kept in memory and reset when the server restarts.

## Connect Claude

Copy `.env.example` to `.env.local`, paste your Anthropic API key after `ANTHROPIC_API_KEY=`, and restart `npm run dev`. The key stays in the local dev server and is never sent to the browser or committed. With a key the app talks to the agent. Without one it uses a fake model. `VITE_PROVIDER` in `.env.local` picks between `agent`, `anthropic` (the bare model), and `mock`.

Works with `npm run dev` and `npm run preview` only: both run the local proxy that holds the key.

## Evals

`agent/charm_evals/` runs suites of tasks against the agent and scores them. Evals never touch your own files folder. Guide: [`agent/evals/README.md`](agent/evals/README.md).

```bash
npm run eval -- run smoke --trials 3
```

After cloning, enable the repo hooks:

```bash
git config core.hooksPath .githooks
```

Agent rules: see `AGENTS.md`. Layer order and the file-claim system in detail: `docs/rules.md`.
