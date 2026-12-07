"""Layer 2: config. Settings read from the environment. Imports: types."""

import os
from pathlib import Path

from ..types import *  # noqa: F403
from ..types import EvalSettings, GateRules, Price
from ..types import __all__ as _types

_EVALS = Path(__file__).resolve().parents[2] / "evals"

settings = EvalSettings(
    suites_dir=_EVALS / "suites",
    runs_dir=Path(os.environ.get("CHARM_EVAL_RUNS_DIR", _EVALS / "runs")),
    scenarios_dir=Path(os.environ.get("CHARM_EVAL_SCENARIOS_DIR", _EVALS / "scenarios")),
    replays_dir=Path(os.environ.get("CHARM_EVAL_REPLAYS_DIR", _EVALS / "replays")),
    # The same defaults the agent uses, so promote moves the harness the agent actually runs.
    harness_dir=Path(os.environ.get("CHARM_HARNESS_DIR", "~/.charm/harness")).expanduser(),
    memory_dir=Path(os.environ.get("CHARM_MEMORY_DIR", "~/.charm/memory")).expanduser(),
    director_dir=Path(os.environ.get("CHARM_DIRECTOR_DIR", "~/.charm/director")).expanduser(),
)

GATE = GateRules()


def self_improve() -> bool:
    """The loop's off switch, shared with the agent. Off (the default): replays still test and
    gate changes, but nothing is promoted, and the agent ignores the harness folder."""
    return os.environ.get("CHARM_SELF_IMPROVE", "") in ("1", "true", "on")

# The tool groups whose prompt a harness version may replace. A test checks this list equals the
# agent's TOOL_PROMPTS (charm_agent/service/harness.py): the agent is the single source.
TOOL_GROUPS: tuple[str, ...] = ("time", "connect", "vault", "linkedin", "gmail", "drive", "calendar", "granola", "messages", "web", "documents", "browser")

# Harness files the agent applies today. A patch touching anything else would replay as no
# change at all, so replay refuses it. Add to this as the agent learns to read each one.
AGENT_READS: tuple[str, ...] = ("prompt.md", "tools/", "skills/", "memory/", "approvals.json")


def haiku_only(name: str) -> str:
    """This project runs on Claude Haiku alone: Sonnet and Opus cost 20 to 40 times as much, and
    a setting that names one stops the program instead of quietly spending."""
    if "haiku" not in name.lower():
        raise RuntimeError(f"{name!r} is not a Haiku model. This project uses Claude Haiku only.")
    return name


def judge_model() -> str:
    """Read when asked, not at import: .env.local is loaded by the agent's own config,
    which runs after this module is imported. An import-time read would miss it."""
    return haiku_only(os.environ.get("CHARM_EVAL_JUDGE_MODEL", "openrouter:anthropic/claude-haiku-5.5"))


def rebuild_model() -> str:
    """Writes personas and checks when rebuild turns a problem into a scenario. Defaults to the
    judge model: it has to judge what right looks like. Read when asked, for the same reason."""
    return haiku_only(os.environ.get("CHARM_EVAL_REBUILD_MODEL") or judge_model())


def traces_dir() -> Path | None:
    """Where the agent writes live traces (the agent's own setting; empty means logging is off)."""
    value = os.environ.get("CHARM_TRACES_DIR", "~/.charm/traces")
    return Path(value).expanduser() if value else None


def issues_path() -> Path:
    """Where the improvement loop's discover step writes the issues it found."""
    return Path(os.environ.get("CHARM_IMPROVE_DIR") or "~/.charm/improve").expanduser() / "issues.json"


def stand_in_model() -> str:
    """Plays the user (the director) and the accounts (tool calls a recording does not cover)
    in a replay. Read when asked, for the same reason as judge_model."""
    return haiku_only(os.environ.get("CHARM_EVAL_STAND_IN_MODEL", "openrouter:anthropic/claude-haiku-5.5"))


# List prices, US dollars per million tokens. A model is matched by the start of its name, so a
# dated id finds its family, and the same model reached directly or through OpenRouter finds one
# entry (see price_of). Update these when the price list changes: a model missing here makes the
# report say the cost is unknown, never guess it.
PRICES: dict[str, Price] = {
    # Anthropic's prices, the same through OpenRouter (checked December 2026).
    "claude-sonnet-5-5": Price(input=2.0, output=10.0, cache_read=0.10, cache_write=2.50, cache_write_1h=4.0),
    # Haiku's price for prompts under 100k tokens; above that OpenRouter charges five times as much.
    "claude-haiku-5-5": Price(input=0.10, output=0.50, cache_read=0.01, cache_write=0.125, cache_write_1h=0.20),
    "claude-opus-5-5": Price(input=4.0, output=20.0, cache_read=0.20, cache_write=5.0, cache_write_1h=8.0),
    # OpenRouter's price (December 2026). DeepSeek caches on its own and charges no write fee:
    # a cache write is billed as ordinary input.
    "deepseek-v4-1-flash": Price(input=0.0503, output=0.48, cache_read=0.018, cache_write=0.0503, cache_write_1h=0.0503),
}
WEB_SEARCH_USD = 0.01  # Per search: $10 per 1,000.


def price_of(model: str) -> Price | None:
    # "anthropic:claude-opus-5-5" and "openrouter:anthropic/claude-opus-5.5" are one model:
    # drop the service and the vendor, and read dots in a version as dashes.
    name = model.split(":", 1)[-1].rsplit("/", 1)[-1].replace(".", "-")
    known = [key for key in PRICES if name.startswith(key)]
    return PRICES[max(known, key=len)] if known else None


__all__ = [*_types, "AGENT_READS", "GATE", "TOOL_GROUPS", "issues_path", "rebuild_model", "self_improve", "stand_in_model", "traces_dir", "PRICES", "WEB_SEARCH_USD", "judge_model", "price_of", "settings"]
