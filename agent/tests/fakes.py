"""Stand-ins shared by the agent's tests."""

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel


def fake_model() -> GenericFakeChatModel:
    """A model that is never called. Building the agent only needs something that is one."""
    return GenericFakeChatModel(messages=iter([]))
