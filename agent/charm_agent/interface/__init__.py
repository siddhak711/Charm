"""Layer 7: interface. The HTTP entry point the web app talks to. Imports: runtime."""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse

from ..runtime import (
    ChatRequest,
    Event,
    ResumeRequest,
    connect_linkedin,
    connections,
    gmail_connect_url,
    linkedin_ready,
    resume_turn,
    run_turn,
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
            yield json.dumps({"type": "error", "message": "ANTHROPIC_API_KEY is not set in .env.local"}) + "\n"
            return
        async for event in events:
            yield json.dumps(event, ensure_ascii=False) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson", headers={"cache-control": "no-store"})


@app.get("/health")
def health() -> dict[str, object]:
    return {"ok": True, "model": settings.model, "has_api_key": settings.has_api_key, "linkedin": linkedin_ready()}


@app.post("/chat")
async def chat(request: ChatRequest) -> StreamingResponse:
    return _respond(run_turn(request))


@app.post("/resume")
async def resume(request: ResumeRequest) -> StreamingResponse:
    return _respond(resume_turn(request))


@app.get("/connections")
def get_connections() -> dict[str, dict[str, object]]:
    try:
        return connections()
    except Exception as error:  # Boundary: Composio is an outside service.
        raise HTTPException(status_code=502, detail=f"Could not reach Composio: {error}") from error


@app.post("/connections/gmail")
def connect_gmail() -> dict[str, str]:
    if not connections()["gmail"]["available"]:
        raise HTTPException(status_code=400, detail="COMPOSIO_API_KEY is not set in .env.local")
    try:
        return {"url": gmail_connect_url()}
    except Exception as error:  # Boundary: Composio is an outside service.
        raise HTTPException(status_code=502, detail=f"Could not start the Gmail sign-in: {error}") from error


_tasks: set[asyncio.Task[None]] = set()


@app.post("/connections/linkedin")
async def start_linkedin() -> dict[str, str]:
    if not connections()["linkedin"]["available"]:
        raise HTTPException(status_code=400, detail="LinkedIn needs uv installed (the uvx command was not found)")
    task = asyncio.get_running_loop().create_task(connect_linkedin())
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return {"status": "connecting"}


def main() -> None:
    import uvicorn

    uvicorn.run(app, host=settings.host, port=settings.port)


__all__ = ["app", "main"]
