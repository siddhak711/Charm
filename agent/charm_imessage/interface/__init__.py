"""Layer 7: interface. The HTTP entry point the iMessage provider calls. Imports: runtime."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from ..runtime import accept, missing_settings, parse_inbound, settings

WEBHOOK_PATH = "/imessage/webhook"
MAX_BODY = 1_000_000


class Handler(BaseHTTPRequestHandler):
    def _send(self, status: int, body: dict[str, object]) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/health":
            self._send(200, {"ok": not missing_settings(), "missing": missing_settings()})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        path, _, query = self.path.partition("?")
        if path != WEBHOOK_PATH:
            return self._send(404, {"error": "not found"})
        length = int(self.headers.get("content-length") or 0)
        if length > MAX_BODY:
            return self._send(413, {"error": "too large"})
        body = self.rfile.read(length)
        try:
            inbound = parse_inbound(dict(self.headers.items()), query, body)
        except PermissionError:
            return self._send(401, {"error": "bad webhook secret"})
        except ValueError as error:
            return self._send(400, {"error": str(error)})
        # Always 200 for a well-formed call, so the provider does not retry ignored messages.
        self._send(200, {"accepted": bool(inbound and accept(inbound))})

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        # The webhook URL carries the secret in its query string. Keep it out of the output.
        print(f"imessage: {(format % args).replace(self.path, self.path.partition('?')[0])}", flush=True)


def main() -> None:
    missing = missing_settings()
    if missing:
        raise SystemExit(f"imessage: set these in .env.local first: {', '.join(missing)}")
    server = ThreadingHTTPServer((settings.host, settings.port), Handler)
    print(f"imessage: listening on http://{settings.host}:{settings.port}{WEBHOOK_PATH}", flush=True)
    server.serve_forever()


__all__ = ["Handler", "main"]
