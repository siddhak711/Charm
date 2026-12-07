"""What the agent is told before its conversation is condensed. service.compaction decides when.

Facts live in /memory/, not in summaries: a summary of a summary drifts. So right before older
history is condensed, the model is asked to save anything durable and to bring its list of open
loops up to date, while the full detail is still in front of it.
"""

from typing import Annotated, Any, NotRequired

from langchain.agents.middleware.types import AgentState, ExtendedModelResponse, PrivateStateAttr
from langchain_core.messages import HumanMessage
from langgraph.types import Command

SAVE_NOTE = (
    "[Note from Charm, not from the user. This conversation is long, and its older part is about to be condensed"
    " into a summary. Before you answer: save anything worth keeping into /memory/ (people, preferences, facts,"
    " decisions; edit an existing note rather than start a second one), and bring /memory/open_loops.md up to"
    " date with every current task, promise, thing waiting on the user, and follow-up, removing what is done."
    " Do that now with your file tools, unless you just did, then carry on with what the user asked. Do not mention"
    " this note.]"
)


class NotesAsked(AgentState):
    # The condensing the agent was last told to save its notes before, by the summary in force then (0: none yet).
    notes_asked_at: Annotated[NotRequired[int], PrivateStateAttr]


def with_save_note(request: Any, messages: list[Any]) -> Any:
    """The model call with these messages and the note after them. The note is not kept in the conversation."""
    return request.override(messages=[*messages, HumanMessage(SAVE_NOTE)])


def recording(response: Any, update: dict[str, Any]) -> ExtendedModelResponse:
    """The model's response, with a change to the thread's state."""
    return ExtendedModelResponse(model_response=response, command=Command(update=update))
