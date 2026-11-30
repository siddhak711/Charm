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

### Other models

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

- **Sign-ins.** The browser keeps its profile in `~/.charm/browser-profile` (`CHARM_AGENT_BROWSER_PROFILE`). `POST /connections/browser` opens that profile in a visible window on this machine; sign in to what the agent should reach, then close the window. `?url=` picks the page it starts on.
- **Approval.** Reading, filling in forms and adding to a cart need no approval. A control that pays, places an order, submits, sends, deletes or accepts is marked `FINAL`: `browser_click` refuses it, and only `browser_confirm_action` presses it, after an Approve click. While no approved action is under way, requests that would complete one are also refused on the wire. The rules are word lists in `agent/charm_agent/providers/_page.py`; they lean toward asking, and they are heuristics, not a proof.
- **Limits.** Only public `http` and `https` addresses: no files, nothing on this machine or its network. Many shops and booking sites turn automated browsers away; `CHARM_AGENT_BROWSER=chrome` (your installed Chrome) and `CHARM_AGENT_BROWSER_VISIBLE=1` get further than the default.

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
