# boardgame-rules backend

API for the boardgame-rules assistant (FastAPI + uv).

## Stage 1 — catalog & PDF preview

Serves the game catalog, original PDFs and covers from local `data/`
folders so the frontend catalog and PDF viewer work end to end.
Conversation endpoints are stubs; PostgreSQL + pgvector + LLM stages
come next (see `../backend.md`).

## Setup

```bash
cd backend
uv sync --python 3.12          # creates .venv and installs deps
cp .env.example .env           # fill in the API keys when required
uv run uvicorn app.main:app --port 8000
```

## Data layout

- `data/rulebooks/` — original PDFs (gitignored: copyrighted material
  stays local) + `catalog.json` (committed).
- `data/covers/` — box cover art (gitignored).
- `catalog.json` fields: `slug`, `title`, `description`,
  `pdf_filename`, `cover_filename`, optional `glossary`.
