# Charm

A minimal agent chat interface for testing.

```bash
npm install
```

```bash
npm run dev
```

## Connect Claude

Copy `.env.example` to `.env.local`, paste your Anthropic API key after `ANTHROPIC_API_KEY=`, and restart `npm run dev`. The key stays in the local dev server and is never sent to the browser or committed. Without a key the app uses a fake model.

Works with `npm run dev` and `npm run preview` only: both run the local proxy that holds the key.

After cloning, enable the repo hooks:

```bash
git config core.hooksPath .githooks
```

Agent rules, layer order, and the file-claim system: see `AGENTS.md`.
