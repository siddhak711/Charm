"""Layer 2: config. Settings read from the environment. Imports: types."""

import os
from pathlib import Path

from ..types import *  # noqa: F403
from ..types import EvalSettings, Price
from ..types import __all__ as _types

_EVALS = Path(__file__).resolve().parents[2] / "evals"

settings = EvalSettings(
    suites_dir=_EVALS / "suites",
    runs_dir=Path(os.environ.get("CHARM_EVAL_RUNS_DIR", _EVALS / "runs")),
)


def judge_model() -> str:
    """Read when asked, not at import: .env.local is loaded by the agent's own config,
    which runs after this module is imported. An import-time read would miss it."""
    return os.environ.get("CHARM_EVAL_JUDGE_MODEL", "anthropic:claude-opus-5-5")


# Anthropic list prices, US dollars per million tokens. A model is matched by the start of
# its name, so a dated id finds its family. Update these when the price list changes: a
# model missing here makes the report say the cost is unknown, never guess it.
PRICES: dict[str, Price] = {
    "claude-sonnet-5-5": Price(input=2.0, output=10.0, cache_read=0.10, cache_write=2.50, cache_write_1h=4.0),
    "claude-opus-5-5": Price(input=4.0, output=20.0, cache_read=0.20, cache_write=5.0, cache_write_1h=8.0),
}
WEB_SEARCH_USD = 0.01  # Per search: $10 per 1,000.


def price_of(model: str) -> Price | None:
    name = model.split(":", 1)[-1]
    known = [key for key in PRICES if name.startswith(key)]
    return PRICES[max(known, key=len)] if known else None


__all__ = [*_types, "PRICES", "WEB_SEARCH_USD", "judge_model", "price_of", "settings"]
