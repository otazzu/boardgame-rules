"""boardgame-rules API.

Stage 1 (preview): serves the game catalog, original PDFs and cover art
from the local `data/` folder so the frontend can render the catalog and
the PDF viewer. Conversation endpoints are stubs until the PostgreSQL +
LLM stage lands.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from functools import lru_cache
from pathlib import Path

import pymupdf  # PyMuPDF (the legacy `fitz` alias is deprecated in 2.x)
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from app import chat, config
from app.catalog import cover_path, load_entries, rulebook_path
from app.db import ensure_schema
from app.llm import AnthropicClient
from app.retrieval import hybrid_search
from app.security import RateLimiter
from app.store import Store

log = logging.getLogger("app.main")

STORE = Store()
LIMITER = RateLimiter(
    max_messages=config.RATE_LIMIT_MAX_MESSAGES,
    window_seconds=config.RATE_LIMIT_WINDOW_SECONDS,
)


class GameEntry(BaseModel):
    """One merged catalog entry (sample catalog.json + catalog-local.json)."""

    slug: str
    title: str
    description: str = ""
    pdf_filename: str
    cover_filename: str | None = None
    glossary: list[str] | None = None


class ChatRequest(BaseModel):
    """POST /api/chat body: only game id, conversation id and message.

    History and system prompts are never accepted from the client, so any
    extra field (history, system, ...) is rejected outright.
    """

    model_config = ConfigDict(extra="forbid")

    game_id: str
    conversation_id: str | None = None
    message: str = Field(min_length=1, max_length=config.MESSAGE_MAX_LENGTH)


@lru_cache(maxsize=1)
def load_catalog() -> tuple[GameEntry, ...]:
    return tuple(GameEntry.model_validate(entry) for entry in load_entries())


def get_game(game_id: str) -> GameEntry:
    for game in load_catalog():
        if game.slug == game_id:
            return game
    raise HTTPException(status_code=404, detail="Game not found")


@lru_cache(maxsize=32)
def page_count(pdf_path: Path) -> int:
    """Cache page counts: opening a 86 MB PDF per request is wasteful."""
    with pymupdf.open(pdf_path) as doc:
        return doc.page_count


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Make sure the schema exists on a fresh deploy; failure is non-fatal
    # (endpoints report it), so the catalog/PDF routes still work.
    try:
        ensure_schema()
    except Exception as exc:  # pragma: no cover - depends on the environment
        log.warning("ensure_schema at startup failed: %s", exc)
    yield


app = FastAPI(title="boardgame-rules API", version="0.3.0", lifespan=lifespan)


# CORS is restricted to the origins in FRONTEND_ORIGIN (comma-separated,
# e.g. production + Amplify preview). Browsers call localhost:3000 ->
# localhost:8000 in development, and the backend must accept it.
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.FRONTEND_ORIGINS,
    allow_credentials=False,  # auth is by X-Session-ID header, not cookies
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/api/games")
def list_games() -> list[dict]:
    games = []
    for game in load_catalog():
        pdf_path = rulebook_path(game.pdf_filename)
        has_pdf = pdf_path.is_file()
        games.append(
            {
                "id": game.slug,
                "slug": game.slug,
                "title": game.title,
                "description": game.description,
                "page_count": page_count(pdf_path) if has_pdf else None,
                "has_pdf": has_pdf,
            }
        )
    return games


@app.get("/api/games/{game_id}/pdf")
def get_pdf(game_id: str) -> FileResponse:
    """Serve the original rulebook PDF (local override first, sample fallback)."""
    game = get_game(game_id)
    # Filenames always come from the catalog, never from user input,
    # which keeps path traversal out of reach.
    pdf_path = rulebook_path(game.pdf_filename)
    if not pdf_path.is_file():
        raise HTTPException(status_code=404, detail="PDF not found")
    return FileResponse(
        pdf_path,
        media_type="application/pdf",
        filename=f"{game.slug}.pdf",
        # no-cache forces revalidation on every use: the ETag/Last-Modified
        # pair returns 304 when the file is unchanged, so replacing a sample
        # PDF with a local override shows up on the next reload instead of
        # being served stale for up to an hour.
        headers={"Accept-Ranges": "bytes", "Cache-Control": "public, no-cache"},
    )


@app.get("/api/games/{game_id}/cover")
def get_cover(game_id: str) -> FileResponse:
    game = get_game(game_id)
    if not game.cover_filename:
        raise HTTPException(status_code=404, detail="Cover not available")
    path = cover_path(game.cover_filename)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Cover not found")
    media_type = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
    return FileResponse(
        path,
        media_type=media_type,
        headers={"Cache-Control": "public, no-cache"},
    )


# --- Conversations & chat (PostgreSQL + LLM) ---


def _session_id(x_session_id: str, request: Request) -> str:
    # The frontend always sends X-Session-ID; the IP is only a fallback so
    # curl/browserless callers still get an isolated bucket.
    return x_session_id or (request.client.host if request.client else "unknown")


@app.get("/api/games/{game_id}/conversations/current")
def current_conversation(
    game_id: str, request: Request, x_session_id: str = Header(default="")
) -> dict:
    game = get_game(game_id)
    return STORE.fetch_conversation(_session_id(x_session_id, request), game.slug)


@app.post("/api/games/{game_id}/conversations/reset")
def reset_conversation(
    game_id: str, request: Request, x_session_id: str = Header(default="")
) -> dict:
    game = get_game(game_id)
    cid = STORE.reset(_session_id(x_session_id, request), game.slug)
    return {"conversation_id": cid}


@app.post("/api/chat")
def chat_endpoint(req: ChatRequest, request: Request, x_session_id: str = Header(default="")):
    game = get_game(req.game_id)
    session_id = _session_id(x_session_id, request)
    ip = request.client.host if request.client else "unknown"
    try:
        llm = AnthropicClient()
    except RuntimeError:
        raise HTTPException(status_code=503, detail="ANTHROPIC_API_KEY not configured")

    def generate():
        yield from chat.chat_stream(
            game_title=game.title,
            game_id=game.slug,
            glossary=game.glossary,
            session_id=session_id,
            ip=ip,
            message=req.message,
            conversation_id=req.conversation_id,
            llm=llm,
            store=STORE,
            limiter=LIMITER,
            retriever=hybrid_search,
        )

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
