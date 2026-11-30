"""Layer 3: repo. Stored data: which thread each sender is on and what awaits approval. Imports: config.

Kept in memory, like the agent's own threads. A restart forgets both together.
"""

from collections import OrderedDict

from ..config import *  # noqa: F403
from ..config import __all__ as _config

_epochs: dict[str, int] = {}
_pending: dict[str, int] = {}
_seen: OrderedDict[str, None] = OrderedDict()
_SEEN_MAX = 500


def thread_id(sender: str) -> str:
    return f"imessage:{sender}:{_epochs.get(sender, 0)}"


def new_thread(sender: str) -> None:
    """Start a fresh conversation for this sender."""
    _pending.pop(thread_id(sender), None)
    _epochs[sender] = _epochs.get(sender, 0) + 1


def pending(thread: str) -> int:
    """How many actions on this thread wait for a yes or no."""
    return _pending.get(thread, 0)


def set_pending(thread: str, count: int) -> None:
    if count:
        _pending[thread] = count
    else:
        _pending.pop(thread, None)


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


__all__ = [*_config, "first_sight", "new_thread", "pending", "set_pending", "thread_id"]
