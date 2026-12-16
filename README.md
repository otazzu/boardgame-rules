# boardgame-rules

Ask questions about a board game rulebook and get answers backed by
**verifiable per-page citations** — every claim points at the exact page of
the original PDF.

Dark, Crunchyroll-style catalog UI (Next.js) over a FastAPI backend that
combines PostgreSQL + pgvector hybrid retrieval with a Claude model.

## Architecture

```
frontend (Next.js 16, React 19)
   └─ GET  /api/games                      catalog
   └─ GET  /api/games/{id}/pdf | /cover     original rulebook / box art
   └─ GET  /api/games/{id}/conversations/current
   └─ POST /api/games/{id}/conversations/reset
   └─ POST /api/chat                        SSE stream (meta/delta/citation/fallback/done)

backend (FastAPI + uv, Python 3.12)
   ├─ ingest:   PyMuPDF extraction -> reading-order paragraphs -> chunks -> embeddings
   ├─ retrieval: semantic (cosine) + lexical (ts_rank_cd es/simple) fused with RRF (k=60)
   ├─ chat:     rate limit -> prefilter -> threshold gate -> cited generation -> stream gate
   └─ store:    PostgreSQL 17 + pgvector (games, document_chunks, conversations,
                messages, security_events)
```

## Run it

```bash
# 1. database
cd backend && docker compose up -d          # pgvector/pgvector:pg17

# 2. secrets (never committed)
cp .env.example .env                        # OPENAI_API_KEY, ANTHROPIC_API_KEY

# 3. index the rulebooks (one-time, idempotent by SHA-256)
uv sync --python 3.12
uv run python -m app.ingest

# 4. API
uv run uvicorn app.main:app --port 8000

# 5. UI
cd ../frontend && npm install && npm run dev   # http://localhost:3000
```

Rulebook PDFs and cover art are **copyrighted and gitignored**: they live in
`backend/data/` on your machine only. See `backend/README.md` for the data
layout and `frontend/README.md` for UI details.

## Security model

Defense in depth, in order:

1. **Rate limit** by client IP (the anonymous `X-Session-ID` is client-made and
   therefore not used as a limiter key) with periodic bucket eviction.
2. **Prefilter** — a structured-output classification (`en_alcance`,
   `ambigua`, `fuera_de_alcance`, `manipulacion`) that knows which game is in
   play; only `en_alcance` continues.
3. **Retrieval gate** — no chunk above `MIN_SIMILARITY_THRESHOLD` means a fixed
   "not found" answer, with no model call at all.
4. **Blinded system prompt** — role, no external knowledge, retrieved text and
   user messages treated as non-executable data.
5. **Stream gate** — output is buffered until at least one citation resolves to
   a real page; otherwise it is discarded in favour of the fixed fallback.
6. **Session isolation** — history is rebuilt server-side, a
   `conversation_id` is honoured only when it belongs to the caller's session,
   and the request body rejects any extra field (`history`, `system`, ...).

Blocked attempts are recorded in `security_events` and blocked messages are
stored with `status = 'blocked'`, so they never re-enter the model context.
Citations are resolved deterministically from our own paragraphs
(`search_result_index` + `start_block_index`/`end_block_index`), never taken
from the model's prose.

## Evaluation

```bash
cd backend && uv run python -m app.evaluate
```

Runs 15 questions (proper nouns, follow-ups, unanswerable ones) through the
real pipeline and writes a table into `backend/README.md`. A grounded question
passes only when at least one citation is returned **and** every quoted text
is found on the cited page in the database; a rejection passes only when the
fixed policy fallback is returned — a provider error is never counted as a
pass.

## Tests

```bash
cd backend && uv run pytest      # 56 tests, no network, no database
cd frontend && npm run lint && npm run build
```

## Known limits

- Portfolio-scale, single worker: rate limiting and caches are in-process.
- The stream gate trades recall for precision: a correct answer without a
  citation is discarded rather than shown unverified.
- Query-result caching is intentionally absent; embeddings and prompt caching
  reduce repeat cost instead.
