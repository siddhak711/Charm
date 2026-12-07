# Text Charm over iMessage

A small server that sits between [Sendblue](https://sendblue.com) (which owns the iMessage number) and the Charm agent. Sendblue calls it when you text the number. It asks the agent over `POST /chat` and texts the reply back. Standard library only.

## Setup

1. Get Sendblue keys and a number:

   ```bash
   npm i -g @sendblue/cli
   ```

   ```bash
   sendblue setup
   ```

2. Add to `.env.local` in the repo root:

   ```
   SENDBLUE_API_KEY_ID=
   SENDBLUE_API_SECRET_KEY=
   SENDBLUE_FROM_NUMBER=+1...          # the Sendblue number
   CHARM_IMESSAGE_ALLOWED=+1...        # your phone. Comma-separated for more of your own: they all share your one conversation. Everyone else is ignored.
   CHARM_IMESSAGE_WEBHOOK_SECRET=      # any long random string
   ```

3. Start the agent (`npm run dev`), then the bridge:

   ```bash
   npm run imessage
   ```

4. Give the bridge a public address. It listens on port 8124:

   ```bash
   cloudflared tunnel --url http://127.0.0.1:8124
   ```

5. In the Sendblue dashboard, under Developer, Webhooks, add a `receive` webhook:

   `https://<tunnel host>/imessage/webhook?secret=<CHARM_IMESSAGE_WEBHOOK_SECRET>`

6. Text the Sendblue number from your phone.

## Run it in the background (macOS)

Steps 3 to 5 by hand stop working when the terminal closes or the tunnel address changes. This installs three services that start at login and restart when they stop: the agent (on port 8125; `npm run dev` then uses it instead of starting its own, so the web page and your texts share one conversation), the bridge, and the tunnel. Each time the tunnel starts, it registers its new address with Sendblue.

```bash
npm run imessage:services -- install
```

`status` and `uninstall` work the same way. Logs are in `~/Library/Logs/charm/`. The services run the code in this checkout, so after changing it, run `install` again. Nothing answers while the Mac is asleep.

## While texting

- Texts and the web page are one conversation. Charm knows what you said on the web, and your texts show up on the web page, marked "By text".
- An action that needs approval arrives as a question. Reply `yes` or `no`. An approval asked for on the web page can be answered by text too: your next text gets the question first, then your `yes` or `no` answers it. A `yes` or `no` only ever answers a question you were texted. A vault form can only be filled in on the web page; reply `no` to skip it.
- A text sent while Charm is still answering waits its turn.
- The conversation is saved by the agent, so restarting the agent or the bridge keeps it.

Optional settings: `CHARM_IMESSAGE_PORT` (8124), `CHARM_IMESSAGE_HOST` (127.0.0.1), `CHARM_AGENT_URL` (`http://127.0.0.1:8123`).
