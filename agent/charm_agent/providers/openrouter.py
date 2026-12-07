"""The OpenRouter model, able to take files back from tools.

The agent's file reader hands a PDF back as a file, not text. OpenRouter's LangChain model converts
files in the user's own messages to the form OpenRouter takes, but sends a tool's files on as they
are, and OpenRouter's own client then refuses the whole request. One PDF read that way breaks every
later turn of the chat, since each one sends the chat's history again. So before each request a
PDF a tool returned becomes its text, which any model reads, and any other file is converted the
way a user's would be.
"""

import base64
from typing import Any

from langchain_core.messages import BaseMessage, ToolMessage
from langchain_core.messages.block_translators.openai import convert_to_openai_data_block
from langchain_openrouter import ChatOpenRouter

from .documents import pdf_text

_DATA_BLOCKS = {"file", "image", "audio"}


def _pdf_block_text(block: dict[str, Any]) -> str:
    try:
        return pdf_text(base64.b64decode(block["base64"]))
    except Exception as error:  # Boundary: a broken or locked PDF becomes a note, not a failed request.
        return f"(could not read this PDF: {error})"


def _tool_block(block: Any) -> Any:
    if not isinstance(block, dict) or block.get("type") not in _DATA_BLOCKS:
        return block
    if block.get("mime_type") == "application/pdf" and "base64" in block:
        return {"type": "text", "text": _pdf_block_text(block)}
    return convert_to_openai_data_block(block)


def tool_files_sendable(message: BaseMessage) -> BaseMessage:
    """A tool result whose files OpenRouter accepts. Anything else, unchanged."""
    if not isinstance(message, ToolMessage) or not isinstance(message.content, list):
        return message
    content = [_tool_block(block) for block in message.content]
    if all(isinstance(block, dict) and block.get("type") == "text" for block in content):
        # All text: sent as one string, which every model takes in a tool result.
        return message.model_copy(update={"content": "\n\n".join(block["text"] for block in content)})
    return message.model_copy(update={"content": content})


# Anthropic's automatic prompt caching: one marker on the request, and Anthropic caches everything up
# to the last message, moving the mark forward as the chat grows. Each step of a task resends the
# step before it whole (instructions, tools, history), so that part is then billed at a tenth of
# the input price. Without it every step paid full price again, over 90% of what a task cost.
CACHE = {"type": "ephemeral"}


class OpenRouterModel(ChatOpenRouter):
    @property
    def _default_params(self) -> dict[str, Any]:
        params = super()._default_params
        if self.model_name.startswith("anthropic/"):
            params.setdefault("cache_control", CACHE)
        return params

    def _create_message_dicts(self, messages: list[BaseMessage], stop: list[str] | None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        return super()._create_message_dicts([tool_files_sendable(m) for m in messages], stop)
