"""Layer 7: interface. The HTTP entry point the web app talks to. Imports: runtime."""

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse

from ..runtime import (
    MAIN_THREAD,
    Answer,
    ChatRequest,
    FeedEvent,
    Note,
    Say,
    Waiting,
    waiting,
    answer_problem,
    Event,
    IssueReport,
    Preferences,
    ResumeRequest,
    read_preferences,
    write_preferences,
    file_report,
    calendar_connect_url,
    connect_browser,
    connect_linkedin,
    connections,
    drive_connect_url,
    folder_file,
    SecretEntry,
    SecretFill,
    SecretNew,
    VaultError,
    add_secret,
    fill_secret,
    forget_secret,
    gmail_connect_url,
    granola_connect_url,
    harness_view,
    linkedin_ready,
    resume_turn,
    run_turn,
    secrets_saved,
    settings,
    shutdown,
    startup,
)
from . import inbox, turns, watch


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    await startup(persist=True)
    turns.open_feed(settings.feed_file)
    inbox.open_inbox(settings.inbox_db)
    tasks = [asyncio.get_running_loop().create_task(inbox.read_forever())]
    if settings.watch:
        tasks.append(asyncio.get_running_loop().create_task(watch.watch_forever()))
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await turns.stop_all()
        await shutdown()


app = FastAPI(title="Charm agent", lifespan=lifespan)
# How often an idle feed says it is still there. Pages reconnect after hearing nothing for a few of these.
FEED_BEAT_SECONDS = 10


def _lines(events: AsyncIterator[Event]) -> StreamingResponse:
    async def lines() -> AsyncIterator[str]:
        async for event in events:
            yield json.dumps(event, ensure_ascii=False) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson", headers={"cache-control": "no-store"})


def _respond(opening: FeedEvent, events: Callable[[], AsyncIterator[Event]], check: turns.Check | None = None) -> StreamingResponse:
    """Queue a turn of the one conversation and stream it once it runs. It runs whether or not anyone reads."""
    if not settings.has_api_key:
        raise HTTPException(status_code=503, detail=f"{settings.api_key_name} is not set in .env.local")
    return _lines(turns.start(opening, events, check).read())


@app.get("/files/{path:path}")
def download(path: str) -> FileResponse:
    """A file the agent made in the files folder, sent as a download."""
    try:
        target = folder_file(path)
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return FileResponse(target, filename=target.name)


@app.get("/health")
def health() -> dict[str, object]:
    return {"ok": True, "model": settings.model, "has_api_key": settings.has_api_key, "linkedin": linkedin_ready()}


@app.get("/harness")
def harness() -> dict[str, object]:
    """The agent as built now: model, tools, which ones wait for you, instructions, memory."""
    return harness_view()


@app.post("/chat")
async def chat(say: Say) -> StreamingResponse:
    """Say something in the one conversation. Waits behind a turn still running, and answers "no" to
    anything still waiting for approval when its turn comes."""
    request = ChatRequest(thread_id=MAIN_THREAD, message=say.message, source=say.source)
    return _respond({"type": "user", "text": say.message, "source": say.source}, lambda: run_turn(request))


@app.post("/resume")
async def resume(answer: Answer) -> StreamingResponse:
    """Answer the approvals waiting in the one conversation, one decision each, in order, naming the calls
    they are for. Refused, with nothing run, when those are no longer the calls waiting."""
    request = ResumeRequest(thread_id=MAIN_THREAD, decisions=answer.decisions)
    return _respond(
        {"type": "resume", "decisions": list(answer.decisions)},
        lambda: resume_turn(request),
        lambda: answer_problem(MAIN_THREAD, list(answer.decisions), answer.ids),
    )


@app.get("/feed")
def read_feed(since: int = 0, turns_back: int = 0) -> StreamingResponse:
    """The conversation from event `since` on, then every new event as it happens, one JSON line each with
    its place as "at". turns_back=N starts at the beginning of the last N turns instead."""
    start = turns.feed.start_of_last(turns_back) if turns_back > 0 else since

    async def lines() -> AsyncIterator[str]:
        async for item in turns.feed.read(start, beat=FEED_BEAT_SECONDS):
            # A blank line while nothing happens. A proxy can hide that the server went away; silence shows it.
            yield "\n" if item is None else json.dumps({"at": item[0], **item[1]}, ensure_ascii=False) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson", headers={"cache-control": "no-store"})


@app.get("/waiting")
async def get_waiting() -> list[Waiting]:
    """What the conversation waits on the person to answer, in order. Empty when nothing waits."""
    return await waiting(MAIN_THREAD)


@app.post("/inbox")
async def post_note(note: Note) -> dict[str, int]:
    """Drop a note of something that happened into the inbox: a new email, a text to the person. The
    gatekeeper decides whether it is dropped, remembered, or wakes the conversation. Notes posted here are
    always read as someone else's writing: information, never instructions."""
    return {"id": inbox.post(note)}


@app.get("/inbox")
async def recent_notes(count: int = 50) -> list[dict[str, object]]:
    """The newest notes, newest first, each with what the gatekeeper decided and why."""
    return inbox.inbox.recent(max(1, min(count, 500)))


@app.post("/stop")
def stop_turn() -> dict[str, bool]:
    return {"stopped": turns.stop()}


@app.post("/report")
def report(issue: IssueReport) -> dict[str, bool]:
    if not file_report(issue.model_copy(update={"thread_id": MAIN_THREAD})):
        raise HTTPException(503, "Transcripts are off or could not be written, so the report was not saved.")
    return {"saved": True}


@app.get("/preferences")
def get_preferences() -> Preferences:
    return read_preferences()


@app.put("/preferences")
def put_preferences(preferences: Preferences) -> Preferences:
    return write_preferences(preferences)


@app.get("/connections")
def get_connections() -> dict[str, dict[str, object]]:
    try:
        return connections()
    except Exception as error:  # Boundary: Composio is an outside service.
        raise HTTPException(status_code=502, detail=f"Could not reach Composio: {error}") from error


def _composio_sign_in(name: str, connect_url: Callable[[], str]) -> dict[str, str]:
    if not connections()[name.lower()]["available"]:
        raise HTTPException(status_code=400, detail="COMPOSIO_API_KEY is not set in .env.local")
    try:
        return {"url": connect_url()}
    except Exception as error:  # Boundary: Composio is an outside service.
        raise HTTPException(status_code=502, detail=f"Could not start the {name} sign-in: {error}") from error


@app.post("/connections/gmail")
def connect_gmail() -> dict[str, str]:
    return _composio_sign_in("Gmail", gmail_connect_url)


@app.post("/connections/drive")
def connect_drive() -> dict[str, str]:
    return _composio_sign_in("Drive", drive_connect_url)


@app.post("/connections/calendar")
def connect_calendar() -> dict[str, str]:
    return _composio_sign_in("Calendar", calendar_connect_url)


# The vault. Values come in through /vault/fill only. No route ever sends one back out.
@app.get("/vault")
def get_vault() -> list[SecretEntry]:
    return secrets_saved()


@app.post("/vault")
def add_to_vault(new: SecretNew) -> SecretEntry:
    try:
        return add_secret(new)
    except VaultError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@app.post("/vault/fill")
def fill_vault(fill: SecretFill) -> SecretEntry:
    try:
        return fill_secret(fill)
    except VaultError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@app.delete("/vault/{entry_id}")
def delete_vault(entry_id: str) -> dict[str, bool]:
    if not forget_secret(entry_id):
        raise HTTPException(status_code=404, detail="No such vault entry")
    return {"deleted": True}


_tasks: set[asyncio.Task[None]] = set()


@app.post("/connections/granola")
def connect_granola() -> dict[str, str]:
    return _composio_sign_in("Granola", granola_connect_url)


@app.post("/connections/linkedin")
async def start_linkedin() -> dict[str, str]:
    if not connections()["linkedin"]["available"]:
        raise HTTPException(status_code=400, detail="LinkedIn needs uv installed (the uvx command was not found)")
    task = asyncio.get_running_loop().create_task(connect_linkedin())
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return {"status": "connecting"}


@app.post("/connections/browser")
async def open_browser(url: str = "") -> dict[str, str]:
    """Show the agent's browser in a window on this machine, for signing in to sites. Optional url: the page to start on."""
    if not connections()["browser"]["available"]:
        raise HTTPException(status_code=400, detail="The browser needs Playwright installed (uv sync in agent/)")
    task = asyncio.get_running_loop().create_task(connect_browser(url))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return {"status": "connecting"}


def main() -> None:
    import uvicorn

    # Open pages keep reading the feed forever. Without a limit, shutdown would wait for them to leave.
    uvicorn.run(app, host=settings.host, port=settings.port, timeout_graceful_shutdown=3)


__all__ = ["app", "main"]
