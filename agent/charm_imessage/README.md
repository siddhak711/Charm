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
   CHARM_IMESSAGE_ALLOWED=+1...        # your phone. Comma-separated for more. Everyone else is ignored.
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

Steps 3 to 5 by hand stop working when the terminal closes or the tunnel address changes. This installs three services that start at login and restart when they stop: the agent (on port 8125, so `npm run dev` keeps 8123), the bridge, and the tunnel. Each time the tunnel starts, it registers its new address with Sendblue.

```bash
npm run imessage:services -- install
```

`status` and `uninstall` work the same way. Logs are in `~/Library/Logs/charm/`. The services run the code in this checkout, so after changing it, run `install` again. Nothing answers while the Mac is asleep.

## While texting

- An action that needs approval arrives as a question. Reply `yes` or `no`.
- `/new` starts a fresh conversation.
- Conversations live in memory. Restarting the agent or the bridge forgets them.

Optional settings: `CHARM_IMESSAGE_PORT` (8124), `CHARM_IMESSAGE_HOST` (127.0.0.1), `CHARM_AGENT_URL` (`http://127.0.0.1:8123`).
