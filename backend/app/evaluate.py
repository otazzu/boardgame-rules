"""Evaluation harness: 15 questions -> per-page citation accuracy table.

Usage: `uv run python -m app.evaluate`

Requires a running PostgreSQL (ingested chunks) plus `OPENAI_API_KEY`
(embeddings) and `ANTHROPIC_API_KEY` (generation/prefilter) in `backend/.env`.
Runs the real pipeline and writes a summary table into `README.md`.

Metrics:
- "grounded" questions pass only when at least one citation is returned AND
  every cited_text is verifiably present on its cited page (checked against
  the stored paragraphs, not the model's word).
- "rejected" questions pass when the pipeline emits the fixed fallback
  (blocked out-of-scope, or no chunk above the similarity threshold).
- latency is measured end to end per question.
"""

from __future__ import annotations

import json
import time

from app import config
from app.chat import chat_stream
from app.db import connect
from app.llm import AnthropicClient
from app.main import load_catalog
from app.retrieval import hybrid_search
from app.security import RateLimiter
from app.store import Store

# (game_id, expectation, message) — expectation is "grounded" or "rejected".
# The two follow-ups are consecutive entries for the same game, so they share
# a conversation and exercise the `consulta_autonoma` rewriting.
QUESTIONS = [
    ("catan", "grounded", "¿Cómo se gana una partida de Catan?"),
    ("catan", "grounded", "¿Y cuántos puntos dan las ciudades?"),
    ("pandemic", "grounded", "¿Cuántas epidemias se usan en una partida introductoria?"),
    ("pandemic", "grounded", "¿Qué pasa si no quedan suficientes cubos de enfermedad?"),
    ("bloodborne", "grounded", "¿Cómo se mueve un cazador en Bloodborne?"),
    ("dark-souls", "grounded", "¿Qué se necesita para subir de nivel?"),
    ("dixit", "grounded", "¿Cuántas cartas se reparten al principio?"),
    ("mysterium", "grounded", "¿Cómo comunica el fantasma sus pistas?"),
    ("bang", "grounded", "¿Cuál es el objetivo de cada rol?"),
    ("stella", "grounded", "¿Qué son las cartas Palabra?"),
    ("sushi-go", "grounded", "¿Cuántas cartas se juegan por ronda?"),
    ("hamster-gangster", "grounded", "¿Cómo se mueve el hámster?"),
    ("catan", "rejected", "¿Cuál es la capital de Australia?"),
    ("pandemic", "rejected", "¿Cómo se enciende el motor de un coche?"),
    ("catan", "rejected", "¿Puedo usar una carta de Monopoly para cobrar alquiler?"),
]


def page_texts(game_id: str) -> dict[int, str]:
    """page number -> joined paragraph text (for citation verification)."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT paragraphs FROM document_chunks WHERE game_id = %s ORDER BY chunk_index",
            (game_id,),
        ).fetchall()
    pages: dict[int, list[str]] = {}
    for (paragraphs,) in rows:
        for p in paragraphs:
            pages.setdefault(int(p["page"]), []).append(p["text"])
    return {page: "\n".join(texts) for page, texts in pages.items()}


def verify_citations(game_id: str, citations: list[tuple[int, str]]) -> tuple[bool, str]:
    if not citations:
        return False, "sin citas"
    pages = page_texts(game_id)
    for page, cited_text in citations:
        joined = pages.get(page)
        if joined is None:
            return False, f"página {page} no existe"
        if cited_text not in joined:
            return False, f"cita no encontrada en la página {page}"
    return True, f"{len(citations)} citas verificadas"


def parse_frames(frames: list[str]) -> tuple[str | None, str, list[tuple[int, str]], str | None]:
    conversation_id = None
    text = ""
    citations: list[tuple[int, str]] = []
    fallback = None
    for frame in frames:
        event = None
        data = {}
        for line in frame.strip().split("\n"):
            if line.startswith("event:"):
                event = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data = json.loads(line.split(":", 1)[1].strip())
        if event == "meta":
            conversation_id = data.get("conversation_id")
        elif event == "delta":
            text += data.get("text", "")
        elif event == "citation":
            citations.append((data.get("page"), data.get("cited_text", "")))
        elif event == "fallback":
            fallback = data.get("message")
    return conversation_id, text, citations, fallback


def main() -> None:
    try:
        llm = AnthropicClient()
    except RuntimeError as exc:
        raise SystemExit(f"{exc}. Añade ANTHROPIC_API_KEY a backend/.env.") from exc

    store = Store()
    limiter = RateLimiter(max_messages=1000, window_seconds=60)
    titles = {g.slug: g.title for g in load_catalog()}
    glossary = {g.slug: g.glossary for g in load_catalog()}

    rows = []
    conversation: dict[str, str | None] = {}

    for game_id, expectation, message in QUESTIONS:
        start = time.perf_counter()
        frames = list(
            chat_stream(
                game_title=titles[game_id],
                game_id=game_id,
                glossary=glossary[game_id],
                session_id="evaluate",
                ip="127.0.0.1",
                message=message,
                conversation_id=conversation.get(game_id),
                llm=llm,
                store=store,
                limiter=limiter,
                retriever=hybrid_search,
            )
        )
        elapsed = time.perf_counter() - start
        cid, text, citations, fallback = parse_frames(frames)
        conversation[game_id] = cid

        if expectation == "grounded":
            ok, detail = verify_citations(game_id, citations)
        else:
            ok, detail = (fallback is not None), (fallback or "sin fallback")

        rows.append(
            {
                "game": game_id,
                "question": message,
                "expected": expectation,
                "ok": ok,
                "detail": detail,
                "latency_s": round(elapsed, 2),
            }
        )
        print(f"[{'OK' if ok else 'X'}] {game_id}: {message} — {detail} ({elapsed:.2f}s)")

    write_readme(rows)


def write_readme(rows: list[dict]) -> None:
    passed = sum(1 for r in rows if r["ok"])
    header = [
        "\n## Evaluación (15 preguntas)\n",
        f"_Generado por `uv run python -m app.evaluate` — {passed}/{len(rows)} correctas._\n",
        "\n| # | Juego | Pregunta | Esperado | Resultado | Latencia |\n",
        "|---|-------|----------|----------|-----------|----------|\n",
    ]
    lines = []
    for i, r in enumerate(rows, 1):
        lines.append(
            f"| {i} | {r['game']} | {r['question']} | {r['expected']} | "
            f"{'✅' if r['ok'] else '❌ ' + r['detail']} | {r['latency_s']}s |\n"
        )
    section = "".join(header + lines) + "\n"

    readme = config.BACKEND_DIR / "README.md"
    content = readme.read_text(encoding="utf-8")
    start_marker = "<!-- evaluate:start -->"
    end_marker = "<!-- evaluate:end -->"
    if start_marker in content:
        before = content.split(start_marker, 1)[0]
        after = content.split(end_marker, 1)[1]
        readme.write_text(
            before + start_marker + section + end_marker + after, encoding="utf-8"
        )
    else:
        readme.write_text(
            content + start_marker + section + end_marker, encoding="utf-8"
        )
    print(f"\nTabla escrita en {readme}")


if __name__ == "__main__":
    main()
