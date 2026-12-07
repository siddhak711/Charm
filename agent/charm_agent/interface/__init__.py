"""Layer 7: interface. The HTTP entry point the web app talks to. Imports: runtime."""

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse

from ..runtime import (
    ChatRequest,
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
from . import turns


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    await startup(persist=True)
    try:
        yield
    finally:
        await turns.stop_all()
        await shutdown()


app = FastAPI(title="Charm agent", lifespan=lifespan)


def _lines(events: AsyncIterator[Event]) -> StreamingResponse:
    async def lines() -> AsyncIterator[str]:
        async for event in events:
            yield json.dumps(event, ensure_ascii=False) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson", headers={"cache-control": "no-store"})


async def _one(event: Event) -> AsyncIterator[Event]:
    yield event


def _respond(thread_id: str, events: Callable[[], AsyncIterator[Event]]) -> StreamingResponse:
    """Start a chat's turn and stream it. The turn runs on whether or not anyone is reading."""
    if not settings.has_api_key:
        return _lines(_one({"type": "error", "message": f"{settings.api_key_name} is not set in .env.local"}))
    turn = turns.start(thread_id, events)
    if turn is None:
        raise HTTPException(status_code=409, detail="This chat is still answering")
    return _lines(turn.read())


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
async def chat(request: ChatRequest) -> StreamingResponse:
    return _respond(request.thread_id, lambda: run_turn(request))


@app.get("/turn/{thread_id}")
def read_turn(thread_id: str, since: int = 0) -> StreamingResponse:
    """A chat's latest turn from event `since` on: still running, or finished while no page was open."""
    turn = turns.find(thread_id)
    if turn is None:
        raise HTTPException(status_code=404, detail="No turn for this chat")
    return _lines(turn.read(since))


@app.post("/turn/{thread_id}/stop")
def stop_turn(thread_id: str) -> dict[str, bool]:
    return {"stopped": turns.stop(thread_id)}


@app.post("/report")
def report(issue: IssueReport) -> dict[str, bool]:
    if not file_report(issue):
        raise HTTPException(503, "Transcripts are off or could not be written, so the report was not saved.")
    return {"saved": True}


@app.post("/resume")
async def resume(request: ResumeRequest) -> StreamingResponse:
    return _respond(request.thread_id, lambda: resume_turn(request))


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

    uvicorn.run(app, host=settings.host, port=settings.port)


__all__ = ["app", "main"]
