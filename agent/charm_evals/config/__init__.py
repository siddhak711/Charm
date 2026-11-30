"""Layer 2: config. Settings read from the environment. Imports: types."""

import os
from pathlib import Path

from ..types import *  # noqa: F403
from ..types import EvalSettings
from ..types import __all__ as _types

_EVALS = Path(__file__).resolve().parents[2] / "evals"

settings = EvalSettings(
    suites_dir=_EVALS / "suites",
    runs_dir=Path(os.environ.get("CHARM_EVAL_RUNS_DIR", _EVALS / "runs")),
    judge_model=os.environ.get("CHARM_EVAL_JUDGE_MODEL", "anthropic:claude-opus-5-5"),
)

__all__ = [*_types, "settings"]
