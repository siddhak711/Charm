# Charm

A minimal agent chat interface for testing.

```bash
npm install
```

```bash
npm run dev
```

That starts the web app, the agent server, and the self-improvement loop's server (for the Harness tab). Needs [uv](https://docs.astral.sh/uv/) for the Python side.

`npm run dev:web` starts the web app alone with simulated replies ("Demo" in the top bar). Add `?preview` to the address for the design preview: press `?` there to step through every state of the chat.

## The agent

`agent/` is a Python agent built on LangChain [deepagents](https://docs.langchain.com/oss/python/deepagents/overview). It searches the web, and reads and writes files only inside one folder (`~/Charm Files` by default). Actions listed in `NEEDS_APPROVAL` in `agent/charm_agent/service/tools.py`, and file deletion, wait for an Approve click. Gmail works through Composio once `COMPOSIO_API_KEY` is set and you use the Connect Gmail button. Google Drive (with Docs), Google Calendar and Granola load the same way, each with its own Connect button; Drive asks twice, once for Drive and once for Docs. LinkedIn works through the Connect LinkedIn button, which opens a browser window on this machine for you to sign in. It uses automated access that LinkedIn's rules prohibit, so it can get your account restricted, and it works for one local user only. There is one ongoing conversation. The web page shows it as one feed, and texting Charm (see `agent/charm_imessage/README.md`) writes into the same one, so a message from either side waits its turn behind a reply still running, and an approval asked for on one side can be answered on the other. A message already on its way when an approval comes up counts as answering it no. The conversation is saved to `~/.charm/state.db` (`CHARM_STATE_DB`), and what the page shows to `~/.charm/feed.jsonl` (`CHARM_FEED_FILE`), so both, and any approval still waiting for you, survive a restart. Only one agent server can have them open at a time: a second one refuses to start. A long conversation is kept short: old tool arguments are shortened, the agent is asked once to save what matters to `~/.charm/memory` and its open-loops list (`open_loops.md`, shown to it on every message), and older history is condensed into a summary at about 80,000 tokens. The full original history and large tool results are kept in `~/.charm/archive` (`CHARM_ARCHIVE_DIR`), which the agent can search, and never in your files folder. Evals, replays and the improvement loop use neither `state.db` nor the archive.

### Other models

**Models.** Everything runs through OpenRouter, so `OPENROUTER_API_KEY` is the one key needed. The agent works on DeepSeek v4.1 Flash. Grading (the evals judge) and review (the self-improvement loop) run on Claude Opus 5.5 through OpenRouter, and replays play the user with Claude Sonnet 5.5. With either key in `.env.local`, the web app talks to the agent; with neither, it shows simulated replies.

`CHARM_AGENT_MODEL=openrouter:<vendor>/<model>` runs the agent on any model [OpenRouter](https://openrouter.ai) serves, with `OPENROUTER_API_KEY` in `.env.local`. Anthropic's own models search the web on Anthropic's servers; any other model gets a `web_search` tool of the same name that searches through OpenRouter (about $0.007 a search, run by the small model in `CHARM_AGENT_SEARCH_MODEL`). Token counts, cached tokens included, reach the eval harness the same way; add the model's prices to `agent/charm_evals/config` or its cost reads "unknown". Screenshots reach only Anthropic models as pictures; for others they are saved in the files folder.

### Reading a web page

`fetch_url` reads one public page by its address and returns its main text with links, capped at about 2,000 tokens a call and continued with `offset`. It runs no JavaScript and signs in nowhere, so it costs a fraction of the browser; the agent is told to prefer it whenever it only needs to read. Like the browser, it reaches public `http` and `https` addresses only.

### Documents

Three tools work on files in the files folder and nowhere else. `read_pdf` returns a PDF's text, by page range. `write_pdf` turns a Markdown or HTML file into a PDF (Letter or A4), embeds pictures from the folder, typesets LaTeX math in Markdown, and reports the page count so a one-page résumé can be checked. `make_chart` draws a line or bar chart from a small table of numbers. `write_pdf` prints through the browser installed below, with scripts off and no network.

### Browser

The agent has its own browser for live websites: it opens pages, reads them as text, clicks, types, picks from dropdowns, attaches files from the files folder and takes screenshots. Install the browser once:

```bash
uv run --directory agent playwright install chromium
```

- **Sign-ins.** The browser keeps its profile in `~/.charm/browser-profile` (`CHARM_AGENT_BROWSER_PROFILE`). The Open browser button (`POST /connections/browser`) opens that profile in a visible window on this machine; sign in to what the agent should reach, then close the window.
- **Approval.** Reading, filling in forms and adding to a cart need no approval. A control that pays, places an order, submits, sends, deletes or accepts is marked `FINAL`: `browser_click` refuses it, and only `browser_confirm_action` presses it, after an Approve click. While no approved action is under way, requests that would complete one are also refused on the wire. The rules are word lists in `agent/charm_agent/providers/_page.py`; they lean toward asking, and they are heuristics, not a proof.
- **Limits.** Only public `http` and `https` addresses: no files, nothing on this machine or its network. Many shops and booking sites turn automated browsers away; `CHARM_AGENT_BROWSER=chrome` (your installed Chrome) and `CHARM_AGENT_BROWSER_VISIBLE=1` get further than the default.

## The vault

Charm asks for passwords and API keys by itself; nobody has to open the vault first. When a task needs one that is not saved, the agent opens a popup over the chat at once, without asking whether to. What you type goes straight to the agent server, is saved encrypted in `~/.charm/vault`, and is never shown to the model, kept in the conversation, or sent back to the page. Each secret is tied to the one site you saved it for and cannot be used anywhere else. Card numbers are refused. The Vault button lists what is saved, adds entries by hand, and removes them.

- **Sign-in pages.** When the agent's browser reaches a page with a password box, the page text it reads ends with a note: what the vault holds for that site, or an instruction to call `request_secret` for it. With a saved entry the agent signs in with `browser_fill_secret`; you are asked only when nothing is saved. `browser_type` refuses password boxes, so a password reaches a page only from the vault.
- **Secrets typed into chat.** Before a message is sent, the page looks for a password ("my github password is ...") or an API key (OpenAI, Anthropic, GitHub, Stripe, AWS and others, by shape). If it finds one, the message is held, the message box is locked, and a popup offers to save it to the vault. Everything from the secret to the end of its line is held back, so every word of a passphrase is covered whatever punctuation it holds, along with every copy of the value you save; the message then goes out with that part replaced by `[saved in the vault as "name"]`. "Not a secret" sends the message as written. A message with a card number in it is not sent. `npm run test:web` tests this.

As a backstop, every tool result is scrubbed before the model reads it: a saved value, plain, URL-encoded, or base64-encoded, is replaced with `[vault secret: name]`. Values under 4 characters are not scrubbed.

The key sits on the same disk as the data, so the encryption protects a copied or synced vault file, not a computer someone else can already sign in to.

### Using a secret from a tool

`browser_fill_secret` is the one tool that does this. It, and any tool after it, must follow these rules:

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
