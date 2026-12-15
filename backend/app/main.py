"""boardgame-rules API.

Stage 1 (preview): serves the game catalog, original PDFs and cover art
from the local `data/` folder so the frontend can render the catalog and
the PDF viewer. Conversation endpoints are stubs until the PostgreSQL +
LLM stage lands.
"""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

import pymupdf  # PyMuPDF (the legacy `fitz` alias is deprecated in 2.x)
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel

# Paths are resolved relative to this file, never to the process cwd,
# so the server works from any launch directory.
BACKEND_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BACKEND_DIR / "data"
RULEBOOKS_DIR = DATA_DIR / "rulebooks"
COVERS_DIR = DATA_DIR / "covers"
CATALOG_PATH = RULEBOOKS_DIR / "catalog.json"

# CORS is restricted to the local frontend origin: the browser calls
# localhost:3000 -> localhost:8000, and the backend must accept it.
FRONTEND_ORIGIN = os.environ.get("FRONTEND_ORIGIN", "http://localhost:3000")


class GameEntry(BaseModel):
    """One entry of data/rulebooks/catalog.json."""

    slug: str
    title: str
    description: str = ""
    pdf_filename: str
    cover_filename: str | None = None
    glossary: list[str] | None = None


@lru_cache(maxsize=1)
def load_catalog() -> tuple[GameEntry, ...]:
    raw = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    return tuple(GameEntry.model_validate(entry) for entry in raw)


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


app = FastAPI(title="boardgame-rules API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[FRONTEND_ORIGIN],
    allow_credentials=False,  # auth is by X-Session-ID header, not cookies
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


@app.get("/api/games")
def list_games() -> list[dict]:
    games = []
    for game in load_catalog():
        pdf_path = RULEBOOKS_DIR / game.pdf_filename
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
    """Serve the original rulebook PDF straight from data/rulebooks/."""
    game = get_game(game_id)
    # Filenames always come from the catalog, never from user input,
    # which keeps path traversal out of reach.
    pdf_path = RULEBOOKS_DIR / game.pdf_filename
    if not pdf_path.is_file():
        raise HTTPException(status_code=404, detail="PDF not found")
    return FileResponse(
        pdf_path,
        media_type="application/pdf",
        filename=f"{game.slug}.pdf",
        headers={"Accept-Ranges": "bytes", "Cache-Control": "public, max-age=3600"},
    )


@app.get("/api/games/{game_id}/cover")
def get_cover(game_id: str) -> FileResponse:
    game = get_game(game_id)
    if not game.cover_filename:
        raise HTTPException(status_code=404, detail="Cover not available")
    cover_path = COVERS_DIR / game.cover_filename
    if not cover_path.is_file():
        raise HTTPException(status_code=404, detail="Cover not found")
    media_type = (
        "image/png" if cover_path.suffix.lower() == ".png" else "image/jpeg"
    )
    return FileResponse(cover_path, media_type=media_type)


# --- Conversation stubs (PostgreSQL + LLM land in the next stage) ---


@app.get("/api/games/{game_id}/conversations/current")
def current_conversation(game_id: str) -> dict:
    get_game(game_id)  # validate the game exists
    return {"conversation_id": None, "messages": []}


@app.post("/api/games/{game_id}/conversations/reset")
def reset_conversation(game_id: str) -> dict:
    get_game(game_id)
    return {"conversation_id": None}
