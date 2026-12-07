"""Layer 3: repo. Stored data: which messages were already handled, and which waiting calls were last texted.
Imports: config.

The conversation itself, and what waits for approval in it, live in the agent. Texts and the web page share them.
"""

from collections import OrderedDict

from ..config import *  # noqa: F403
from ..config import __all__ as _config

_seen: OrderedDict[str, None] = OrderedDict()
_SEEN_MAX = 500
# The ids of the calls the last text asked about. A yes or no answers those, and only those.
_asked: list[str] = []


def first_sight(message_id: str) -> bool:
    """False when this message was already handled. Providers resend webhooks."""
    if not message_id:
        return True
    if message_id in _seen:
        return False
    _seen[message_id] = None
    if len(_seen) > _SEEN_MAX:
        _seen.popitem(last=False)
    return True


def asked() -> list[str]:
    return list(_asked)


def set_asked(ids: list[str]) -> None:
    _asked[:] = ids


__all__ = [*_config, "asked", "first_sight", "set_asked"]
