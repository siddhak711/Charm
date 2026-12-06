"""Layer 2: config. Settings read from the environment. Imports: types."""

import os
from pathlib import Path

from ..types import *  # noqa: F403
from ..types import ImproveSettings
from ..types import __all__ as _types

_AGENT = Path(__file__).resolve().parents[2]

try:  # The key lives in the repo-root .env.local. Missing dotenv only matters for live model calls.
    from dotenv import load_dotenv

    load_dotenv(_AGENT.parent / ".env.local")
    load_dotenv(_AGENT.parent / ".env")
except ImportError:
    pass

settings = ImproveSettings(
    # As in the agent's config: an empty value turns live chats off.
    traces_dir=Path(_traces).expanduser() if (_traces := os.environ.get("CHARM_TRACES_DIR", "~/.charm/traces")) else None,
    eval_runs_dir=Path(os.environ.get("CHARM_EVAL_RUNS_DIR") or _AGENT / "evals" / "runs").expanduser(),
    out_dir=Path(os.environ.get("CHARM_IMPROVE_DIR") or "~/.charm/improve").expanduser(),
    harness_dir=_AGENT / "charm_agent",
)


def improve_model() -> str:
    # Anthropic's model, reached through OpenRouter so one key serves the agent and its review.
    return os.environ.get("CHARM_IMPROVE_MODEL", "openrouter:anthropic/claude-opus-5.5")


__all__ = [*_types, "improve_model", "settings"]
