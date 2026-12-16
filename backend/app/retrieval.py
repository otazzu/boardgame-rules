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
    """Full-text top-N over the spanish + simple tsvector columns."""
    rows = conn.execute(
        f"""
        SELECT {CHUNK_COLUMNS},
               ts_rank_cd(tsv_spanish, plainto_tsquery('spanish', %(q)s))
             + ts_rank_cd(tsv_simple,  plainto_tsquery('simple',  %(q)s)) AS rank
        FROM document_chunks
        WHERE game_id = %(game_id)s
          AND (tsv_spanish @@ plainto_tsquery('spanish', %(q)s)
            OR tsv_simple  @@ plainto_tsquery('simple',  %(q)s))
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


def hybrid_search(
    game_id: str,
    query: str,
    limit: int | None = None,
    pool: int = 20,
) -> HybridResult:
    """Run both searches in parallel, fuse with RRF and gate by threshold."""
    limit = limit or config.RETRIEVAL_LIMIT
    query_vector = embed_query(query)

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

    best = max((c.cosine for c in chunks), default=0.0)
    return HybridResult(
        chunks=chunks,
        best_cosine=best,
        above_threshold=best >= config.MIN_SIMILARITY_THRESHOLD,
    )
