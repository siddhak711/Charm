"""The user's switches, saved in one small file so they last across restarts."""

import json
import logging
import os
import threading

from ..config import Preferences, settings

_log = logging.getLogger("uvicorn.error")
_lock = threading.Lock()
# The browser asks on every request, so the file is read again only when it changes.
_cache: tuple[tuple[int, int] | None, Preferences] = (None, Preferences())


def read_preferences() -> Preferences:
    """The saved switches. A missing or unreadable file means the defaults: everything asks."""
    global _cache
    path = settings.preferences_file
    try:
        stat = path.stat()
        stamp = (stat.st_mtime_ns, stat.st_size)
        if _cache[0] == stamp:
            return _cache[1]
        _cache = (stamp, Preferences.model_validate(json.loads(path.read_text())))
        return _cache[1]
    except FileNotFoundError:
        return Preferences()
    except (OSError, ValueError) as error:  # Includes JSON and validation errors.
        _log.warning("ignoring %s: %s", path, error)
        return Preferences()


def write_preferences(preferences: Preferences) -> Preferences:
    """Save the switches, owner-only, swapped in whole so a crash cannot leave half a file."""
    path = settings.preferences_file
    with _lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(path.name + ".tmp")
        with open(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as file:
            file.write(preferences.model_dump_json())
        os.replace(temp, path)
    return preferences
