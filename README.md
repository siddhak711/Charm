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

## The vault

When a task needs a password or API key, the agent opens a form in the chat instead of asking for it in a message. What you type goes straight to the agent server, is saved encrypted in `~/.charm/vault`, and is never shown to the model, kept in the conversation, or sent back to the page. Each secret is tied to the one site you saved it for and cannot be used anywhere else. Card numbers are refused. The Vault button lists what is saved, adds entries by hand, and removes them.

As a backstop, every tool result is scrubbed before the model reads it: a saved value, plain, URL-encoded, or base64-encoded, is replaced with `[vault secret: name]`. Values under 4 characters are not scrubbed.

The key sits on the same disk as the data, so the encryption protects a copied or synced vault file, not a computer someone else can already sign in to.

### Using a secret from a tool

Nothing uses a saved secret yet. A tool that fills a sign-in page must follow these rules:

- Get the value only from `secret_for_site(entry_id, page_address)` in `agent/charm_agent/service/vault.py`. It refuses any site but the one the secret was saved for. Pass the address the page is really on, not one the model supplied.
- Type the value straight into the page. Never return it, log it, or put it in an event.
- Scrubbing cannot see into pictures. Return no screenshot while a filled-in value is on the page: submit the form first, or blank the field.
- Keep the agent's browser away from this computer's own addresses (`localhost`, `127.0.0.1`). The vault's own routes live there.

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
