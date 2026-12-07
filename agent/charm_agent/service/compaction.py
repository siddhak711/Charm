"""Keeping one conversation that never ends short enough to think in. Imports: providers.

Long arguments of old tool calls are shortened first. When a model call reaches the hard limit,
the agent is first told to save what matters to its notes, and condensing waits while it does, so
the full detail is still in front of it. Then older history is condensed into a summary with fixed
sections, and the full original goes to the archive, where the agent can search it. Two things are
never condensed away: the system prompt and /memory/open_loops.md, which is read again for every call.
"""

from collections.abc import Awaitable, Callable
from typing import Any

from deepagents.middleware import SummarizationMiddleware
from deepagents.middleware.memory import MemoryMiddleware
from deepagents.middleware.summarization import SUMMARIZATION_EVENT_KEY, SummarizationState, _is_context_overflow

from ..providers import COMPACT_KEEP_TOKENS, COMPACT_TRIGGER_TOKENS, TRUNCATE_ARGS_TOKENS, NotesAsked, recording, with_save_note
from .harness import MEMORY_ROUTE

# Where the agent keeps its list of open loops, in the memory folder. Always in front of the model.
OPEN_LOOPS = "/memory/open_loops.md"
# Where the full text of condensed history goes, under the archive (service.harness.ARCHIVE_ROUTE).
HISTORY_DIR = "/archive/conversation_history/"

# The sections are fixed so that nothing the user is counting on is left out of a summary. No braces
# in here: the summarizer fills in {messages} with str.format.
SUMMARY_PROMPT = f"""You are condensing the oldest part of an assistant's one long, ongoing conversation with its user.
This summary replaces that part of the conversation, so the assistant must be able to carry on from it alone.
Keep every name, date, number, file name and address exactly as written. Leave out small talk and anything the
assistant can look up again. Write each section as short bullet points, and write "None" for an empty one.

Use exactly these sections, in this order:

## In progress
Work begun and not finished: what it is, what is done, what is next.

## Promised to the user
Everything the assistant said it would do or deliver, with any deadline.

## Waiting on the user
Questions asked, approvals pending, and anything the assistant needs from the user before it can go on.

## Reminders and follow-ups
Reminders set, things to check later, and when.

## People involved
Who they are and what the conversation has said about each (their role, what they asked for).

## Recent decisions
What was decided, and why, in the latest stretch.

## Full detail
The full conversation is saved under {HISTORY_DIR} and can be searched with grep. Say that, and name the
topics a later question might need from it.

Respond with the summary only.

<messages>
Messages to summarize:
{{messages}}
</messages>"""


class PinnedNotes(MemoryMiddleware):
    """Puts the memory files in front of the model on every model call, read fresh.

    MemoryMiddleware reads them once per thread and keeps them in the thread's state, which suits a
    short chat. This conversation never ends, so a note changed days ago would never be seen again.
    """

    @property
    def name(self) -> str:
        # The name of the middleware create_deep_agent adds for memory=, so this one takes its place.
        return "MemoryMiddleware"

    def modify_request(self, request: Any) -> Any:
        found = {}
        for path, response in zip(self.sources, self._backend.download_files(self.sources), strict=True):
            if response.error is None and response.content is not None:
                found[path] = response.content.decode("utf-8")
        return super().modify_request(request.override(state={**request.state, "memory_contents": found}))


class CondenseState(SummarizationState, NotesAsked):
    """The summarizer's own state, and which summary the agent was last told to save its notes before."""


def _saving_notes(messages: list[Any]) -> bool:
    """Whether the agent's last step only worked on its notes, and it has not answered yet."""
    if not messages or messages[-1].type != "tool":
        return False
    step = next(m for m in reversed(messages) if m.type == "ai")
    paths = [str(call["args"].get("file_path") or call["args"].get("path") or "") for call in step.tool_calls]
    return bool(paths) and all((path.rstrip("/") + "/").startswith(MEMORY_ROUTE) for path in paths)


class Condense(SummarizationMiddleware):
    """Condenses older history, but only after the agent has had the chance to save what matters.

    When condensing is due and the agent has not been told since the last one, the call goes out
    whole with the note added, for that call only. Calls stay whole, with the note, while the agent's
    last step only worked on its notes; the first call after that condenses. So no step, however
    large, condenses detail the agent never had in front of it while saving. A call too big for the
    model condenses at once.
    """

    state_schema = CondenseState

    @property
    def name(self) -> str:
        # The name of the summarizer create_deep_agent adds, so this one takes its place.
        return "SummarizationMiddleware"

    def _notes_first(self, request: Any) -> tuple[Any, dict[str, int]] | None:
        """This call, whole and with the note, and what to record, while the notes come before condensing."""
        summary = request.state.get(SUMMARIZATION_EVENT_KEY) or {}
        at = summary.get("cutoff_index", 0)
        asked = request.state.get("notes_asked_at") == at
        messages = self._get_effective_messages(request)
        if asked and not _saving_notes(messages):
            return None
        size = self._count_tokens(messages, request.system_message, request.tools)
        messages, shortened = self._truncate_args(messages, size)
        if shortened:
            size = self._count_tokens(messages, request.system_message, request.tools)
        if not self._should_summarize(messages, size) or self._over_budget(request, size):
            return None
        return with_save_note(request, messages), {} if asked else {"notes_asked_at": at}

    def wrap_model_call(self, request: Any, handler: Callable[[Any], Any]) -> Any:
        first = self._notes_first(request)
        if first is None:
            return super().wrap_model_call(request, handler)
        try:
            response = handler(first[0])
        except Exception as error:
            if not _is_context_overflow(error):
                raise
            return super().wrap_model_call(request, handler)
        return recording(response, first[1]) if first[1] else response

    async def awrap_model_call(self, request: Any, handler: Callable[[Any], Awaitable[Any]]) -> Any:
        first = self._notes_first(request)
        if first is None:
            return await super().awrap_model_call(request, handler)
        try:
            response = await handler(first[0])
        except Exception as error:
            if not _is_context_overflow(error):
                raise
            return await super().awrap_model_call(request, handler)
        return recording(response, first[1]) if first[1] else response


def summarizer(model: Any, backend: Any) -> Condense:
    """The condensing step, with this agent's limits. It replaces the one create_deep_agent adds."""
    return Condense(
        model=model,
        backend=backend,
        trigger=("tokens", COMPACT_TRIGGER_TOKENS),
        keep=("tokens", COMPACT_KEEP_TOKENS),
        summary_prompt=SUMMARY_PROMPT,
        # Summarize everything older than the kept stretch, not just its last few thousand tokens.
        trim_tokens_to_summarize=None,
        truncate_args_settings={"trigger": ("tokens", TRUNCATE_ARGS_TOKENS), "keep": ("tokens", COMPACT_KEEP_TOKENS)},
    )


def pinned_notes(backend: Any) -> PinnedNotes:
    return PinnedNotes(backend=backend, sources=[OPEN_LOOPS], add_cache_control=True)
