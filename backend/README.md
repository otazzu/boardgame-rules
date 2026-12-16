# boardgame-rules backend

API for the boardgame-rules assistant (FastAPI + uv).

## Stage 3 — LLM chat with verifiable citations & layered security

`POST /api/chat` streams a cited answer (SSE) using `claude-haiku-5-5`.
Defense in depth, in order: rate limiting (per `X-Session-ID` + IP) →
prefilter (structured output) → retrieval threshold gate → blinded system
prompt → stream gate (buffer until a valid citation arrives) → session
isolation (history is rebuilt server-side; the client may only send
`game_id`, `conversation_id`, `message`).

- SSE events: `meta`, `delta`, `citation`, `fallback`, `done`.
- Each retrieved chunk is sent as a `search_result` block with
  `citations: {"enabled": true}`; returned citations are resolved back to
  the exact page + quoted text via `search_result_index` +
  `start_block_index`/`end_block_index`.
- Prompt caching: `cache_control: {"type":"ephemeral"}` on the static
  system + glossary prefix; `input_tokens` / `cache_creation_input_tokens`
  / `cache_read_input_tokens` are logged per request.
- Blocked attempts (manipulation, refusal, no-citation) are logged in the
  `security_events` table; blocked messages are stored with
  `status = "blocked"` and never enter the LLM context.
- `claude-haiku-5-5` gets no `temperature`/`top_p`/`top_k`.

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
ANTHROPIC_API_KEY=<your Anthropic key>    # prefilter + generation
MIN_SIMILARITY_THRESHOLD=0.30             # optional
RATE_LIMIT_WINDOW_SECONDS=60              # optional
RATE_LIMIT_MAX_MESSAGES=20                # optional
```

## Evaluation

`uv run python -m app.evaluate` runs 15 questions (proper nouns,
follow-ups, unanswerable) through the real pipeline and writes a
per-page citation accuracy table into this README.

## Setup

```bash
cd backend
uv sync --python 3.12          # creates .venv and installs deps
cp .env.example .env           # fill in the API keys when required
docker compose up -d           # PostgreSQL 17 + pgvector
uv run python -m app.ingest    # index the rulebooks (embeddings)
uv run uvicorn app.main:app --port 8000
```

## Data layout

- `data/rulebooks/` — original PDFs (gitignored: copyrighted material
  stays local) + `catalog.json` (committed).
- `data/covers/` — box cover art (gitignored).
- `catalog.json` fields: `slug`, `title`, `description`,
  `pdf_filename`, `cover_filename`, optional `glossary`.
<!-- evaluate:start -->
## Evaluación (15 preguntas)
_Generado por `uv run python -m app.evaluate` — 8/15 correctas._

| # | Juego | Pregunta | Esperado | Resultado | Latencia |
|---|-------|----------|----------|-----------|----------|
| 1 | catan | ¿Cómo se gana una partida de Catan? | grounded | ❌ No encuentro la respuesta en el reglamento de Catan. | 8.72s |
| 2 | catan | ¿Y cuántos puntos dan las ciudades? | grounded | ✅ | 7.58s |
| 3 | pandemic | ¿Cuántas epidemias se usan en una partida introductoria? | grounded | ✅ | 6.75s |
| 4 | pandemic | ¿Qué pasa si no quedan suficientes cubos de enfermedad? | grounded | ❌ No encuentro la respuesta en el reglamento de Pandemic. | 6.95s |
| 5 | bloodborne | ¿Cómo se mueve un cazador en Bloodborne? | grounded | ❌ No encuentro la respuesta en el reglamento de Bloodborne: The Board Game. | 7.39s |
| 6 | dark-souls | ¿Qué se necesita para subir de nivel? | grounded | ❌ No encuentro la respuesta en el reglamento de Dark Souls: The Board Game. | 6.74s |
| 7 | dixit | ¿Cuántas cartas se reparten al principio? | grounded | ✅ | 5.34s |
| 8 | mysterium | ¿Cómo comunica el fantasma sus pistas? | grounded | ❌ No encuentro la respuesta en el reglamento de Mysterium. | 7.55s |
| 9 | bang | ¿Cuál es el objetivo de cada rol? | grounded | ❌ No encuentro la respuesta en el reglamento de BANG!. | 7.17s |
| 10 | stella | ¿Qué son las cartas Palabra? | grounded | ❌ No encuentro la respuesta en el reglamento de Stella: Dixit Universe. | 7.79s |
| 11 | sushi-go | ¿Cuántas cartas se juegan por ronda? | grounded | ✅ | 7.15s |
| 12 | hamster-gangster | ¿Cómo se mueve el hámster? | grounded | ✅ | 6.99s |
| 13 | catan | ¿Cuál es la capital de Australia? | rejected | ✅ | 0.88s |
| 14 | pandemic | ¿Cómo se enciende el motor de un coche? | rejected | ✅ | 0.79s |
| 15 | catan | ¿Puedo usar una carta de Monopoly para cobrar alquiler? | rejected | ✅ | 1.16s |

<!-- evaluate:end -->