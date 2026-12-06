"""Layer 4: providers. The outside world: the model the loop thinks with. Imports: repo.

langchain is imported inside the class so everything else works on a bare Python install.
"""

import subprocess
import sys
from typing import Any

from ..repo import *  # noqa: F403
from ..repo import ImproveError, improve_model, improve_price, settings
from ..repo import __all__ as _repo


class LiveModel:
    """A real model, picked by CHARM_IMPROVE_MODEL."""

    def __init__(self, name: str | None = None) -> None:
        try:
            from langchain.chat_models import init_chat_model
        except ImportError:
            raise ImproveError("langchain is not installed: run this through npm run improve (uv)") from None
        self.name = name or improve_model()
        self._model = init_chat_model(self.name, max_tokens=16000)
        self.usd: float | None = 0.0  # Estimated spend so far. None: the provider reported no token counts.

    def _invoke(self, call: Any) -> Any:
        from langchain_core.callbacks import get_usage_metadata_callback

        with get_usage_metadata_callback() as usage:
            answer = call()
        used = list(usage.usage_metadata.values())
        if not used:
            self.usd = None
        elif self.usd is not None:
            low, high = improve_price()
            self.usd += sum(u.get("input_tokens", 0) * low + u.get("output_tokens", 0) * high for u in used) / 1e6
        return answer

    def json(self, system: str, user: str, schema: dict[str, Any]) -> dict[str, Any]:
        # json_schema makes the provider hold the answer to the schema. The default, a forced tool
        # call, cannot be forced on models that always think, so they may answer in prose instead.
        structured = self._model.with_structured_output(schema, method="json_schema")
        answer = self._invoke(lambda: structured.invoke([("system", system), ("user", user)]))
        if not isinstance(answer, dict):
            raise ImproveError(f"the model returned {type(answer).__name__}, not an object")
        return answer

    def text(self, system: str, user: str) -> str:
        answer = self._invoke(lambda: self._model.invoke([("system", system), ("user", user)]))
        return answer.text if isinstance(answer.text, str) else str(answer.content)


def run_evals(args: list[str]) -> tuple[int, str, str]:
    """The evals command line, as a separate process: this package has no import door to it."""
    done = subprocess.run([sys.executable, "-m", "charm_evals", *args], cwd=settings.agent_dir, capture_output=True, text=True)
    return done.returncode, done.stdout, done.stderr


__all__ = [*_repo, "LiveModel", "run_evals"]
