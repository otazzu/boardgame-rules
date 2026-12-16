"""Persistence for conversations, messages and blocked-attempt logging.

Every method opens its own short-lived connection (autocommit) so the
conversation can be read/modified from streaming endpoints without holding
a transaction open across an LLM stream.
"""

from __future__ import annotations

import json

from app.db import connect


class Store:
    def get_or_create_conversation(self, session_id: str, game_id: str) -> str:
        with connect() as conn:
            row = conn.execute(
                "SELECT id FROM conversations WHERE session_id = %s AND game_id = %s "
                "ORDER BY created_at DESC, id DESC LIMIT 1",
                (session_id, game_id),
            ).fetchone()
            if row:
                return str(row[0])
            return self._insert_conversation(conn, session_id, game_id)

    def reset(self, session_id: str, game_id: str) -> str:
        """Start a fresh conversation (the old one stays, but is no longer current)."""
        with connect() as conn:
            return self._insert_conversation(conn, session_id, game_id)

    @staticmethod
    def _insert_conversation(conn, session_id: str, game_id: str) -> str:
        row = conn.execute(
            "INSERT INTO conversations (session_id, game_id) VALUES (%s, %s) RETURNING id",
            (session_id, game_id),
        ).fetchone()
        return str(row[0])

    def append_message(
        self,
        conversation_id: str,
        role: str,
        text: str,
        citations: list[dict] | None = None,
        status: str = "ok",
    ) -> None:
        with connect() as conn:
            conn.execute(
                "INSERT INTO messages (conversation_id, role, text, citations, status) "
                "VALUES (%s, %s, %s, %s, %s)",
                (
                    conversation_id,
                    role,
                    text,
                    json.dumps(citations) if citations else None,
                    status,
                ),
            )

    def last_clean_messages(self, conversation_id: str, limit: int) -> list[dict]:
        """Most recent non-blocked messages, oldest first (for LLM context)."""
        with connect() as conn:
            rows = conn.execute(
                "SELECT role, text FROM messages "
                "WHERE conversation_id = %s AND status = 'ok' "
                "ORDER BY id DESC LIMIT %s",
                (conversation_id, limit),
            ).fetchall()
        return [{"role": r[0], "text": r[1]} for r in reversed(rows)]

    def fetch_conversation(self, session_id: str, game_id: str) -> dict:
        with connect() as conn:
            row = conn.execute(
                "SELECT id FROM conversations WHERE session_id = %s AND game_id = %s "
                "ORDER BY created_at DESC, id DESC LIMIT 1",
                (session_id, game_id),
            ).fetchone()
            if not row:
                return {"conversation_id": None, "messages": []}
            rows = conn.execute(
                "SELECT role, text, citations, status FROM messages "
                "WHERE conversation_id = %s ORDER BY id ASC",
                (row[0],),
            ).fetchall()
        return {
            "conversation_id": str(row[0]),
            "messages": [
                {
                    "role": r[0],
                    "text": r[1],
                    "citations": r[2] or [],
                    "status": r[3],
                }
                for r in rows
            ],
        }

    def log_security_event(
        self, session_id: str, game_id: str, kind: str, detail: str = ""
    ) -> None:
        with connect() as conn:
            conn.execute(
                "INSERT INTO security_events (session_id, game_id, kind, detail) "
                "VALUES (%s, %s, %s, %s)",
                (session_id, game_id, kind, detail),
            )
