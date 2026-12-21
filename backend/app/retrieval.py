"""Hybrid retrieval: pgvector cosine + PostgreSQL full-text, fused with RRF.

Design notes (why, not just what):
- Raw scores from cosine similarity and ts_rank_cd live on different
  scales, so they are never summed. Reciprocal Rank Fusion (k=60)
  combines *ranks* instead, which is scale-free and robust.
- Both searches always filter by game_id: a Catan question must never
  surface Pandemic chunks.
- The semantic and lexical queries run in parallel (two connections,
  one thread each) to halve retrieval latency.
- Before any generation, the best cosine similarity must clear
  MIN_SIMILARITY_THRESHOLD; otherwise the caller answers with the
  fixed "not found in the rulebook" message and never calls the LLM.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

import openai
import psycopg

from app import config
from app.db import connect

# Rank 1 (best) maps to 1/(k+1); rrf_fuse receives 0-based ranks.
def rrf_fuse(rank_lists: list[list[Any]], k: int = 60) -> list[Any]:
    """Fuse several ranked ID lists into one ordering using RRF."""
    scores: dict[Any, float] = {}
    for ranks in rank_lists:
        for rank, item_id in enumerate(ranks):
            scores[item_id] = scores.get(item_id, 0.0) + 1.0 / (k + rank + 1)
    return [item for item, _ in sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))]


@dataclass
class RetrievedChunk:
    id: int
    game_id: str
    chunk_index: int
    text: str
    paragraphs: list[dict]
    section: str | None
    page_start: int
    page_end: int
    cosine: float


@dataclass
class HybridResult:
    chunks: list[RetrievedChunk]
    best_cosine: float
    above_threshold: bool


CHUNK_COLUMNS = (
    "id, game_id, chunk_index, text, paragraphs, section, page_start, page_end"
)


def _row_to_chunk(row: tuple, cosine: float) -> RetrievedChunk:
    return RetrievedChunk(
        id=row[0],
        game_id=row[1],
        chunk_index=row[2],
        text=row[3],
        paragraphs=row[4],
        section=row[5],
        page_start=row[6],
        page_end=row[7],
        cosine=cosine,
    )


def embed_query(text: str) -> list[float]:
    client = openai.OpenAI(api_key=config.OPENAI_API_KEY)
    resp = client.embeddings.create(
        model=config.EMBEDDING_MODEL,
        input=[text],
        dimensions=config.EMBEDDING_DIMENSIONS,
    )
    return resp.data[0].embedding


def semantic_search(
    conn: psycopg.Connection, game_id: str, query_vector: list[float], limit: int
) -> dict[int, tuple[tuple, float]]:
    """Cosine-similarity top-N, keyed by chunk id."""
    import json

    rows = conn.execute(
        f"""
        SELECT {CHUNK_COLUMNS},
               1 - (embedding <=> %(vec)s::vector) AS cosine
        FROM document_chunks
        WHERE game_id = %(game_id)s AND embedding IS NOT NULL
        ORDER BY embedding <=> %(vec)s::vector
        LIMIT %(limit)s
        """,
        {"vec": json.dumps(query_vector), "game_id": game_id, "limit": limit},
    ).fetchall()
    return {row[0]: (row[:-1], float(row[-1])) for row in rows}


def lexical_search(
    conn: psycopg.Connection, game_id: str, query: str, limit: int
) -> dict[int, tuple]:
    """Full-text top-N over the spanish + simple tsvector columns.

    The question is stemmed and OR-joined instead of using
    plainto_tsquery: plainto ANDs every content word of a conversational
    question ('pas' & 'result' & 'final' & 'empat'), and rule text almost
    never contains the interrogative phrasing, so the AND semantics
    returned zero rows and the "hybrid" search silently degraded to
    semantic-only (sushi-go tie-break regression). OR semantics restore
    the lexical signal: exact rule words like "empate" or "Pudin" match
    even when "pasa"/"resultado" do not appear in the rulebook.
    """
    rows = conn.execute(
        f"""
        WITH terms_spanish AS (
            SELECT string_agg(quote_literal(lex), ' | ') AS or_query
            FROM unnest(tsvector_to_array(to_tsvector('spanish', %(q)s))) AS lex
        ),
        terms_simple AS (
            SELECT string_agg(quote_literal(lex), ' | ') AS or_query
            FROM unnest(tsvector_to_array(to_tsvector('simple', %(q)s))) AS lex
        )
        SELECT {CHUNK_COLUMNS},
               coalesce(ts_rank_cd(tsv_spanish, to_tsquery('spanish', tsp.or_query)), 0)
             + coalesce(ts_rank_cd(tsv_simple,  to_tsquery('simple',  tsi.or_query)), 0) AS rank
        FROM document_chunks
        CROSS JOIN terms_spanish tsp
        CROSS JOIN terms_simple tsi
        WHERE game_id = %(game_id)s
          AND (tsv_spanish @@ to_tsquery('spanish', tsp.or_query)
            OR tsv_simple  @@ to_tsquery('simple',  tsi.or_query))
        ORDER BY rank DESC
        LIMIT %(limit)s
        """,
        {"q": query, "game_id": game_id, "limit": limit},
    ).fetchall()
    return {row[0]: row[:-1] for row in rows}


def cosine_for_ids(
    conn: psycopg.Connection, ids: list[int], query_vector: list[float]
) -> dict[int, float]:
    """Cosine similarity for chunks that only appeared in the lexical top-N."""
    if not ids:
        return {}
    import json

    rows = conn.execute(
        """
        SELECT id, 1 - (embedding <=> %(vec)s::vector) AS cosine
        FROM document_chunks
        WHERE id = ANY(%(ids)s) AND embedding IS NOT NULL
        """,
        {"vec": json.dumps(query_vector), "ids": ids},
    ).fetchall()
    return {row[0]: float(row[1]) for row in rows}


# --- retrieval safety nets (sushi-go tie-break regression) ---


def missing_neighbors(hit_indices: list[int], radius: int = 1) -> list[int]:
    """Chunk indices within `radius` of a hit that are not hits themselves.

    Chunking can leave a heading at the end of one chunk and its body in
    the next; expanding each hit with its neighbours guarantees that a
    retrieved heading always arrives together with its body. radius=0
    disables the expansion.
    """
    hits = set(hit_indices)
    out: set[int] = set()
    for h in hits:
        for d in range(-radius, radius + 1):
            if d:
                n = h + d
                if n >= 0 and n not in hits:
                    out.add(n)
    return sorted(out)


def small_doc_bypass(total_chunks: int, max_chunks: int) -> bool:
    """True when the whole rulebook fits the chunk budget (0 disables).

    Short rulebooks cost a few thousand tokens in full; ranking them can
    only lose answers, never add relevance.
    """
    return 0 < max_chunks and total_chunks <= max_chunks


def count_chunks(conn: psycopg.Connection, game_id: str) -> int:
    return conn.execute(
        "SELECT count(*) FROM document_chunks WHERE game_id = %(g)s", {"g": game_id}
    ).fetchone()[0]


def fetch_all_chunks(conn: psycopg.Connection, game_id: str) -> list[tuple]:
    """Every chunk of a game in document order."""
    return conn.execute(
        f"SELECT {CHUNK_COLUMNS} FROM document_chunks "
        "WHERE game_id = %(g)s ORDER BY chunk_index",
        {"g": game_id},
    ).fetchall()


def fetch_chunks_by_indices(
    conn: psycopg.Connection, game_id: str, indices: list[int]
) -> list[tuple]:
    """Chunks at the given indices (missing indices are simply absent)."""
    if not indices:
        return []
    return conn.execute(
        f"SELECT {CHUNK_COLUMNS} FROM document_chunks "
        "WHERE game_id = %(g)s AND chunk_index = ANY(%(idx)s) "
        "ORDER BY chunk_index",
        {"g": game_id, "idx": indices},
    ).fetchall()


def hybrid_search(
    game_id: str,
    query: str,
    limit: int | None = None,
    pool: int = 20,
) -> HybridResult:
    """Run both searches in parallel, fuse with RRF and gate by threshold.

    Two safety nets added after the sushi-go tie-break regression (the
    answer chunk existed but never reached the LLM context):
    - small-document bypass: when the whole rulebook fits the chunk
      budget, every chunk is sent in document order and ranking is
      skipped entirely;
    - neighbour expansion: each fused hit also pulls chunk_index±radius
      so a retrieved heading always arrives with its body.
    The similarity gate always reflects the direct hits (never the
    expanded context), so "not found in the rulebook" keeps its meaning.
    """
    limit = limit or config.RETRIEVAL_LIMIT
    query_vector = embed_query(query)

    with connect() as conn:
        total = count_chunks(conn, game_id)

    if small_doc_bypass(total, config.SMALL_DOC_MAX_CHUNKS):
        with connect() as conn:
            rows = fetch_all_chunks(conn, game_id)
            cosines = cosine_for_ids(conn, [r[0] for r in rows], query_vector)
        chunks = [_row_to_chunk(r, cosines.get(r[0], 0.0)) for r in rows]
        best = max((c.cosine for c in chunks), default=0.0)
        return HybridResult(
            chunks=chunks,
            best_cosine=best,
            above_threshold=best >= config.MIN_SIMILARITY_THRESHOLD,
        )

    def run_semantic() -> dict[int, tuple[tuple, float]]:
        with connect() as conn:
            return semantic_search(conn, game_id, query_vector, pool)

    def run_lexical() -> dict[int, tuple]:
        with connect() as conn:
            return lexical_search(conn, game_id, query, pool)

    with ThreadPoolExecutor(max_workers=2) as executor:
        sem_future = executor.submit(run_semantic)
        lex_future = executor.submit(run_lexical)
        sem = sem_future.result()
        lex = lex_future.result()

    fused_ids = rrf_fuse([list(sem.keys()), list(lex.keys())], k=config.RRF_K)[
        :limit
    ]
    if not fused_ids:
        return HybridResult(chunks=[], best_cosine=0.0, above_threshold=False)

    missing = [i for i in fused_ids if i not in sem]
    extra_cosines: dict[int, float] = {}
    if missing:
        with connect() as conn:
            extra_cosines = cosine_for_ids(conn, missing, query_vector)

    chunks: list[RetrievedChunk] = []
    for chunk_id in fused_ids:
        if chunk_id in sem:
            row, cosine = sem[chunk_id]
        else:
            row = lex[chunk_id]
            cosine = extra_cosines.get(chunk_id, 0.0)
        chunks.append(_row_to_chunk(row, cosine))

    # The gate reflects the direct hits only; expansion adds context.
    best = max((c.cosine for c in chunks), default=0.0)
    above = best >= config.MIN_SIMILARITY_THRESHOLD

    if config.NEIGHBOR_RADIUS > 0:
        wanted = missing_neighbors(
            [c.chunk_index for c in chunks], config.NEIGHBOR_RADIUS
        )[:limit]
        if wanted:
            with connect() as conn:
                rows = fetch_chunks_by_indices(conn, game_id, wanted)
                nbr_cosines = cosine_for_ids(
                    conn, [r[0] for r in rows], query_vector
                )
            chunks += [
                _row_to_chunk(r, nbr_cosines.get(r[0], 0.0)) for r in rows
            ]

    return HybridResult(chunks=chunks, best_cosine=best, above_threshold=above)
