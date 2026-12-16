"""Database connection and schema management (PostgreSQL 17 + pgvector)."""

from __future__ import annotations

import psycopg

from app import config

SCHEMA_SQL = """
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS games (
    id            TEXT PRIMARY KEY,
    title         TEXT NOT NULL,
    description   TEXT NOT NULL DEFAULT '',
    pdf_filename  TEXT NOT NULL,
    cover_filename TEXT,
    glossary      JSONB,
    pdf_sha256    TEXT,
    page_count    INTEGER,
    ingested_at   TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS document_chunks (
    id          BIGSERIAL PRIMARY KEY,
    game_id     TEXT NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    text        TEXT NOT NULL,
    paragraphs  JSONB NOT NULL,
    section     TEXT,
    page_start  INTEGER NOT NULL,
    page_end    INTEGER NOT NULL,
    embedding   vector(%(embedding_dim)s),
    embedding_model TEXT,
    tsv_spanish TSVECTOR GENERATED ALWAYS AS (to_tsvector('spanish', text)) STORED,
    tsv_simple  TSVECTOR GENERATED ALWAYS AS (to_tsvector('simple', text)) STORED,
    UNIQUE (game_id, chunk_index)
);

CREATE INDEX IF NOT EXISTS idx_chunks_tsv_spanish
    ON document_chunks USING GIN (tsv_spanish);
CREATE INDEX IF NOT EXISTS idx_chunks_tsv_simple
    ON document_chunks USING GIN (tsv_simple);
CREATE INDEX IF NOT EXISTS idx_chunks_embedding
    ON document_chunks USING hnsw (embedding vector_cosine_ops);

CREATE TABLE IF NOT EXISTS conversations (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id  TEXT NOT NULL,
    game_id     TEXT NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_conversations_session
    ON conversations (session_id, game_id, created_at DESC);

CREATE TABLE IF NOT EXISTS messages (
    id              BIGSERIAL PRIMARY KEY,
    conversation_id UUID NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role            TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    text            TEXT NOT NULL,
    citations       JSONB,
    status          TEXT NOT NULL DEFAULT 'ok',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_messages_conversation
    ON messages (conversation_id, id);

CREATE TABLE IF NOT EXISTS security_events (
    id          BIGSERIAL PRIMARY KEY,
    session_id  TEXT NOT NULL,
    game_id     TEXT,
    kind        TEXT NOT NULL,
    detail      TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""


def connect() -> psycopg.Connection:
    """Open a new connection (autocommit): callers manage transactions."""
    return psycopg.connect(config.DATABASE_URL, autocommit=True)


def ensure_schema() -> None:
    """Create extension, tables and indexes if they do not exist yet."""
    sql = SCHEMA_SQL % {"embedding_dim": config.EMBEDDING_DIMENSIONS}
    with connect() as conn:
        conn.execute(sql)
