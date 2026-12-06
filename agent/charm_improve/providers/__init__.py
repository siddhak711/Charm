"""Layer 4: providers. The outside world: the model the loop thinks with. Imports: repo.

langchain is imported inside the class so everything else works on a bare Python install.
"""

from typing import Any

from ..repo import *  # noqa: F403
from ..repo import ImproveError, improve_model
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

    def json(self, system: str, user: str, schema: dict[str, Any]) -> dict[str, Any]:
        # json_schema makes the provider hold the answer to the schema. The default, a forced tool
        # call, cannot be forced on models that always think, so they may answer in prose instead.
        answer = self._model.with_structured_output(schema, method="json_schema").invoke([("system", system), ("user", user)])
        if not isinstance(answer, dict):
            raise ImproveError(f"the model returned {type(answer).__name__}, not an object")
        return answer

    def text(self, system: str, user: str) -> str:
        answer = self._model.invoke([("system", system), ("user", user)])
        return answer.text if isinstance(answer.text, str) else str(answer.content)


__all__ = [*_repo, "LiveModel"]
