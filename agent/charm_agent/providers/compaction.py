"""Before the conversation is condensed, tell the agent once to put what matters into its notes.

Facts live in /memory/, not in summaries: a summary of a summary drifts. So when the conversation
grows to the soft limit, the model is asked to save anything durable and to bring its list of open
loops up to date, while the full detail is still in front of it.
"""

from collections.abc import Awaitable, Callable
from typing import Annotated, Any, NotRequired

from langchain.agents.middleware import AgentMiddleware
from langchain.agents.middleware.types import AgentState, ExtendedModelResponse, PrivateStateAttr
from langchain_core.messages import HumanMessage
from langchain_core.messages.utils import count_tokens_approximately
from langgraph.types import Command

from ..repo import MEMORY_SAVE_TOKENS

# The one way the agent counts a conversation, here and in the summarizer, so the two limits agree.
count_tokens = count_tokens_approximately

SAVE_NOTE = (
    "[Note from Charm, not from the user. This conversation is long, and its older part will soon be condensed"
    " into a summary. Before you answer: save anything worth keeping into /memory/ (people, preferences, facts,"
    " decisions; edit an existing note rather than start a second one), and bring /memory/open_loops.md up to"
    " date with every current task, promise, thing waiting on the user, and follow-up, removing what is done."
    " Do that now with your file tools, then carry on with what the user asked. Do not mention this note.]"
)


class SaveNotesState(AgentState):
    # Whether the note has been given since the conversation was last condensed.
    notes_asked: Annotated[NotRequired[bool], PrivateStateAttr]


class SaveNotesFirst(AgentMiddleware):
    """Adds SAVE_NOTE to the model's view of the conversation the first time it reaches `threshold`.

    It goes once per crossing: the thread remembers it was given, and forgets when condensing brings
    the conversation back under the threshold, so it is given again the next time the conversation grows.
    The note is shown for that one model call and is not kept in the conversation.

    Sits inside the summarizer, so it sees the conversation as the model will: after condensing.
    """

    state_schema = SaveNotesState

    def __init__(self, threshold: int | None = None) -> None:
        self.threshold = MEMORY_SAVE_TOKENS if threshold is None else threshold

    def _plan(self, request: Any) -> tuple[Any, dict[str, bool]]:
        """The request to send, and the state to change, if any."""
        asked = bool(request.state.get("notes_asked"))
        size = count_tokens([m for m in (request.system_message, *request.messages) if m is not None], tools=request.tools)
        if size < self.threshold:
            return request, ({"notes_asked": False} if asked else {})
        if asked:
            return request, {}
        return request.override(messages=[*request.messages, HumanMessage(SAVE_NOTE)]), {"notes_asked": True}

    def wrap_model_call(self, request: Any, handler: Callable[[Any], Any]) -> Any:
        request, update = self._plan(request)
        response = handler(request)
        return ExtendedModelResponse(model_response=response, command=Command(update=update)) if update else response

    async def awrap_model_call(self, request: Any, handler: Callable[[Any], Awaitable[Any]]) -> Any:
        request, update = self._plan(request)
        response = await handler(request)
        return ExtendedModelResponse(model_response=response, command=Command(update=update)) if update else response
