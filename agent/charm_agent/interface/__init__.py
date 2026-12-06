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
    ResumeRequest,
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
    linkedin_ready,
    resume_turn,
    run_turn,
    secrets_saved,
    settings,
    shutdown,
    startup,
)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    await startup()
    try:
        yield
    finally:
        await shutdown()


app = FastAPI(title="Charm agent", lifespan=lifespan)


def _respond(events: AsyncIterator[Event]) -> StreamingResponse:
    async def lines() -> AsyncIterator[str]:
        if not settings.has_api_key:
            yield json.dumps({"type": "error", "message": f"{settings.api_key_name} is not set in .env.local"}) + "\n"
            return
        async for event in events:
            yield json.dumps(event, ensure_ascii=False) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson", headers={"cache-control": "no-store"})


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


@app.post("/chat")
async def chat(request: ChatRequest) -> StreamingResponse:
    return _respond(run_turn(request))


@app.post("/report")
def report(issue: IssueReport) -> dict[str, bool]:
    if not file_report(issue):
        raise HTTPException(503, "Transcripts are off or could not be written, so the report was not saved.")
    return {"saved": True}


@app.post("/resume")
async def resume(request: ResumeRequest) -> StreamingResponse:
    return _respond(resume_turn(request))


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
