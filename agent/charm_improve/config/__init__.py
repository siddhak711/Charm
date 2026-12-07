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
    agent_dir=_AGENT,
    harness_store=Path(os.environ.get("CHARM_HARNESS_DIR", "~/.charm/harness")).expanduser(),
    memory_dir=Path(os.environ.get("CHARM_MEMORY_DIR", "~/.charm/memory")).expanduser(),
    scenarios_dir=Path(os.environ.get("CHARM_EVAL_SCENARIOS_DIR") or _AGENT / "evals" / "scenarios").expanduser(),
)


def haiku_only(name: str) -> str:
    """This project runs on Claude Haiku alone: Sonnet and Opus cost 20 to 40 times as much, and
    a setting that names one stops the program instead of quietly spending."""
    if "haiku" not in name.lower():
        raise RuntimeError(f"{name!r} is not a Haiku model. This project uses Claude Haiku only.")
    return name


def improve_model() -> str:
    # Anthropic's model, reached through OpenRouter so one key serves the agent and its review.
    return haiku_only(os.environ.get("CHARM_IMPROVE_MODEL", "openrouter:anthropic/claude-haiku-5.5"))


def improve_price() -> tuple[float, float]:
    """Dollars per million tokens, (in, out), to estimate what the review model costs. The default
    is a rough list price; set CHARM_IMPROVE_PRICE=<in>,<out> to match the model in use."""
    try:
        low, high = os.environ.get("CHARM_IMPROVE_PRICE", "0.1,0.5").split(",")
        return float(low), float(high)
    except ValueError:
        return 0.1, 0.5


__all__ = [*_types, "improve_model", "improve_price", "settings"]
