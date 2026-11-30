#!/usr/bin/env python3
"""Keep the iMessage bridge reachable: open a tunnel, point Sendblue at it, exit when it dies.

A quick tunnel gets a new address on every start, so each start re-registers the
"receive" webhook. Exits non-zero when the tunnel stops answering; the service
manager starts it again.
"""

import json
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent"))
from charm_imessage.config import missing_settings, settings  # noqa: E402

WEBHOOKS = f"{settings.api_base}/account/webhooks"
ADDRESS = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
CHECK_EVERY = 30
FAILURES_ALLOWED = 3


def say(text: str) -> None:
    print(f"tunnel: {text}", flush=True)


def call(method: str, url: str, body: dict | None = None, sendblue: bool = False) -> tuple[int, str]:
    headers = {"content-type": "application/json", "user-agent": "curl/8"}
    if sendblue:
        headers |= {"sb-api-key-id": settings.api_key_id, "sb-api-secret-key": settings.api_secret}
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:  # noqa: S310 - URLs come from settings.
            return response.status, response.read().decode()
    except urllib.error.HTTPError as error:
        return error.code, ""
    except OSError:
        return 0, ""


def healthy(address: str) -> bool:
    return call("GET", f"{address}/health")[0] == 200


def register(address: str) -> None:
    """Make this address the only quick-tunnel "receive" webhook. Other webhooks are left alone."""
    status, text = call("GET", WEBHOOKS, sendblue=True)
    if status != 200:
        raise SystemExit(f"tunnel: could not list Sendblue webhooks (HTTP {status})")
    listed = json.loads(text).get("webhooks", {}).get("receive", [])
    urls = [entry if isinstance(entry, str) else entry.get("url", "") for entry in listed]
    stale = [url for url in urls if ADDRESS.match(url) and not url.startswith(address)]
    hook = f"{address}/imessage/webhook?secret={quote(settings.webhook_secret, safe='')}"
    status, _ = call("POST", WEBHOOKS, {"webhooks": [hook], "type": "receive"}, sendblue=True)
    if status != 200:
        raise SystemExit(f"tunnel: could not register the webhook (HTTP {status})")
    if stale:
        call("DELETE", WEBHOOKS, {"webhooks": stale, "type": "receive"}, sendblue=True)
    say(f"Sendblue now calls {address}/imessage/webhook ({len(stale)} old address removed)")


def main() -> None:
    if missing_settings():
        raise SystemExit(f"tunnel: set these in .env.local first: {', '.join(missing_settings())}")
    local = f"http://{settings.host}:{settings.port}"
    tunnel = subprocess.Popen(  # noqa: S603
        ["cloudflared", "tunnel", "--no-autoupdate", "--url", local],  # noqa: S607
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )

    def stop(code: int) -> None:
        tunnel.terminate()
        raise SystemExit(code)

    signal.signal(signal.SIGTERM, lambda *_: stop(0))
    signal.signal(signal.SIGINT, lambda *_: stop(0))

    found: list[str] = []

    def read() -> None:
        for line in tunnel.stderr:
            match = ADDRESS.search(line)
            if match and not found:
                found.append(match.group())

    threading.Thread(target=read, daemon=True).start()

    deadline = time.monotonic() + 90
    while not (found and healthy(found[0])):
        if tunnel.poll() is not None or time.monotonic() > deadline:
            say("the tunnel did not come up")
            stop(1)
        time.sleep(2)
    address = found[0]
    register(address)

    failures = 0
    while failures < FAILURES_ALLOWED:
        time.sleep(CHECK_EVERY)
        if tunnel.poll() is not None:
            break
        failures = 0 if healthy(address) else failures + 1
    say("the tunnel stopped answering")
    stop(1)


if __name__ == "__main__":
    main()
