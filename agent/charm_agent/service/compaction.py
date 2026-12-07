"""Keeping one conversation that never ends short enough to think in. Imports: providers.

Three layers, cheapest first. Long arguments of old tool calls are shortened. At the soft limit the
agent saves what matters to its notes (providers.SaveNotesFirst). At the hard limit older history is
condensed into a summary with fixed sections, and the full original goes to the archive, where
the agent can search it. Two things are never condensed away: the system prompt and
/memory/open_loops.md, which is read again for every turn.
"""

from typing import Any

from deepagents.middleware import SummarizationMiddleware
from deepagents.middleware.memory import MemoryMiddleware

from ..providers import COMPACT_KEEP_TOKENS, COMPACT_TRIGGER_TOKENS, TRUNCATE_ARGS_TOKENS, count_tokens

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


def summarizer(model: Any, backend: Any) -> SummarizationMiddleware:
    """The condensing step, with this agent's limits. It replaces the one create_deep_agent adds."""
    return SummarizationMiddleware(
        model=model,
        backend=backend,
        trigger=("tokens", COMPACT_TRIGGER_TOKENS),
        keep=("tokens", COMPACT_KEEP_TOKENS),
        token_counter=count_tokens,
        summary_prompt=SUMMARY_PROMPT,
        # Summarize everything older than the kept stretch, not just its last few thousand tokens.
        trim_tokens_to_summarize=None,
        truncate_args_settings={"trigger": ("tokens", TRUNCATE_ARGS_TOKENS), "keep": ("tokens", COMPACT_KEEP_TOKENS)},
    )


def pinned_notes(backend: Any) -> PinnedNotes:
    return PinnedNotes(backend=backend, sources=[OPEN_LOOPS], add_cache_control=True)
