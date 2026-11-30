"""Layer 7: interface. The HTTP entry point the web app talks to. Imports: runtime."""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import StreamingResponse

from ..runtime import ChatRequest, Event, ResumeRequest, linkedin_ready, resume_turn, run_turn, settings, shutdown, startup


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


def main() -> None:
    import uvicorn

    uvicorn.run(app, host=settings.host, port=settings.port)


__all__ = ["app", "main"]
