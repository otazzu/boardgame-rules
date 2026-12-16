# boardgame-rules backend

API for the boardgame-rules assistant (FastAPI + uv).

## Stage 1 — catalog & PDF preview

Serves the game catalog, original PDFs and covers from local `data/`
folders so the frontend catalog and PDF viewer work end to end.
Conversation endpoints are stubs; PostgreSQL + pgvector + LLM stages
come next.

## Stage 2 — persistence & hybrid retrieval

- PostgreSQL 17 + pgvector: `docker compose up -d` (container `boardgame-db`).
- `uv run python -m app.ingest` — idempotent CLI (SHA-256 fingerprint per
  PDF): PyMuPDF extraction with multi-column reading order, hidden-text
  filtering (tiny font / out of bounds / background colour), chunks that
  keep their ordered paragraph list, embeddings with
  `text-embedding-3-large` (1536 dims).
- `app/retrieval.py` — semantic (cosine) + lexical (`ts_rank_cd` over
  `spanish` and `simple` tsvector) search in parallel, fused with
  Reciprocal Rank Fusion (k=60) and gated by `MIN_SIMILARITY_THRESHOLD`.
- Tests: `uv run pytest` (pure functions: RRF, columns, hidden text,
  chunking).
- Hidden-text filter: spans < 4pt or outside the page are dropped;
  light-coloured spans are rendered and dropped only when the page
  behind them shows no contrast (white-on-white), so white text on dark
  panels is kept. Suspicious spans are logged.
- `uv run python -m app.ingest --force` re-extracts and re-embeds every
  PDF even when its fingerprint is unchanged (use it after changing
  extraction or chunking code).

### Required environment (`backend/.env`, created manually)

```
DATABASE_URL=postgresql://boardgame:boardgame@localhost:5432/boardgame
OPENAI_API_KEY=<your OpenAI key>          # embeddings: ingest + retrieval
ANTHROPIC_API_KEY=<your Anthropic key>    # chat generation (stage 3)
MIN_SIMILARITY_THRESHOLD=0.30             # optional
```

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
