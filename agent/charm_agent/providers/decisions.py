"""Two small judgments through OpenRouter, for the inbox's gatekeeper: typed answers from a decision model
(such as TypeSafe's Jev), and one JSON object from a chat model. Each returns what it cost."""

import asyncio
import json
import urllib.error
import urllib.request
from typing import Any

_OPENROUTER = "https://openrouter.ai/api"


def _post(path: str, body: dict[str, Any], key: str, timeout: float) -> dict[str, Any]:
    request = urllib.request.Request(
        f"{_OPENROUTER}{path}",
        data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"{body['model']} answered {error.code}: {error.read()[:300].decode(errors='replace')}") from None


async def decide(model: str, state: str, questions: dict[str, Any], key: str, timeout: float = 20) -> tuple[dict[str, Any], float]:
    """(answers by question key, cost in dollars). Raises on any failure: no answer is not a safe answer."""
    body = await asyncio.to_thread(_post, "/alpha/decisions", {"model": model, "state": state, "questions": questions}, key, timeout)
    return body["answers"], float(body.get("usage", {}).get("cost") or 0)


async def ask_json(model: str, system: str, user: str, key: str, timeout: float = 30) -> tuple[dict[str, Any], float]:
    """(the JSON object the model answered, cost in dollars). Raises when it answered anything else."""
    request = {
        "model": model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "response_format": {"type": "json_object"},
        # A quick judgment needs no thinking, and thinking would spend the answer's whole budget.
        "reasoning": {"enabled": False},
        "max_tokens": 300,
        "usage": {"include": True},
    }
    body = await asyncio.to_thread(_post, "/v1/chat/completions", request, key, timeout)
    text = (body["choices"][0]["message"]["content"] or "").strip()
    # Some models wrap JSON in a code fence even when asked for an object.
    try:
        answer = json.loads(text.removeprefix("```json").removeprefix("```").removesuffix("```"))
    except json.JSONDecodeError:
        answer = None
    if not isinstance(answer, dict):
        stop = body["choices"][0].get("finish_reason")
        raise ValueError(f"{model} did not answer with an object (stopped: {stop}): {text[:200]}")
    return answer, float(body.get("usage", {}).get("cost") or 0)
