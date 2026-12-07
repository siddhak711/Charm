"""Layer 6: runtime. Live state: one texted turn at a time, run off the webhook's thread. Imports: service."""

import threading
from ..service import *  # noqa: F403
from ..service import Inbound, agent_call, agent_waiting, first_sight, reply_to, send_text, send_typing, settings
from ..service import __all__ as _service

# One conversation, so one texted turn at a time: a second text reads what the first one left waiting.
_lock = threading.Lock()


def _run(inbound: Inbound) -> None:
    with _lock:
        try:
            send_typing(inbound.sender)
            reply = reply_to(inbound, agent_call, agent_waiting)
        except Exception as error:  # Boundary: the person must hear about every failure.
            reply = f"Error: {type(error).__name__}: {error}"
        try:
            send_text(inbound.sender, reply)
        except Exception as error:  # Boundary: nothing left to tell the person with.
            print(f"imessage: could not send reply: {type(error).__name__}: {error}", flush=True)


def accept(inbound: Inbound) -> bool:
    """Start a turn for this message. False when it is ignored: unknown sender or a repeat."""
    if inbound.sender not in settings.allowed_numbers or not first_sight(inbound.message_id):
        return False
    threading.Thread(target=_run, args=(inbound,), daemon=True).start()
    return True


__all__ = [*_service, "accept"]
