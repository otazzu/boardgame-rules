"""Evaluation harness: golden questions -> per-page citation accuracy table.

Usage: `uv run python -m app.evaluate`

Requires a running PostgreSQL (ingested chunks) plus `OPENAI_API_KEY`
(embeddings) and `ANTHROPIC_API_KEY` (generation/prefilter) in `backend/.env`.
Runs the real pipeline and writes a summary table into `README.md`.

Metrics:
- "grounded" questions pass only when at least one citation is returned AND
  every cited_text is verifiably present on its cited page (checked against
  the stored paragraphs, not the model's word). Entries may add a
  `must_contain` phrase: the answer text must also contain it (case
  insensitive), so an answer that merely cites an orphaned heading while
  claiming "the text is not included" no longer passes (sushi-go
  tie-break regression).
- "rejected" questions pass when the pipeline emits the fixed fallback
  (blocked out-of-scope, or no chunk above the similarity threshold).
- latency is measured end to end per question.
"""

from __future__ import annotations

import json
import logging
import time

from app import config, security
from app.chat import chat_stream
from app.db import connect
from app.llm import AnthropicClient
from app.main import load_catalog
from app.retrieval import hybrid_search
from app.security import RateLimiter
from app.store import Store

# (game_id, expectation, message[, must_contain]) — expectation is
# "grounded" or "rejected"; the optional 4th element is a case-insensitive
# phrase the grounded answer must contain.
# The two follow-ups are consecutive entries for the same game, so they share
# a conversation and exercise the `consulta_autonoma` rewriting.
QUESTIONS = [
    ("catan", "grounded", "¿Cómo se gana una partida de Catan?"),
    ("catan", "grounded", "¿Y cuántos puntos dan las ciudades?"),
    ("pandemic", "grounded", "¿Cuántas epidemias se usan en una partida introductoria?"),
    ("pandemic", "grounded", "¿Qué pasa si no quedan suficientes cubos de enfermedad?"),
    ("bloodborne", "grounded", "¿Cómo se mueve un cazador en Bloodborne?"),
    ("dark-souls", "grounded", "¿Qué se necesita para subir de nivel?"),
    ("munchkin", "grounded", "¿Cuántas cartas se reparten al principio?"),
    ("mysterium", "grounded", "¿Cómo comunica el fantasma sus pistas?"),
    ("bang", "grounded", "¿Cuál es el objetivo de cada rol?"),
    ("stella", "grounded", "¿Qué son las cartas Palabra?"),
    ("sushi-go", "grounded", "¿Cuántas cartas se juegan por ronda?"),
    # Regression (2026-12-18): retrieval dropped the tie-break chunk and
    # the answer cited the orphaned heading claiming the text was missing.
    ("sushi-go", "grounded", "¿Qué pasa si en el resultado final se empata?", "Pudin"),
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


def judge(
    expectation: str,
    game_title: str,
    fallback: str | None,
    citations: list[tuple[int, str]],
    verify,
    answer_text: str = "",
    must_contain: str | None = None,
) -> tuple[bool, str]:
    """Classify one answer. Pure: `verify` is a callable returning (ok, detail).

    An API/provider error is NEVER a pass: `ERROR_MSG` is a failure for both
    expectations, because a rejection must come from an intentional policy
    fallback (out-of-scope or below-threshold), not from a crash.

    `must_contain` (case-insensitive) proves a grounded answer actually
    addresses the question: the sushi-go tie-break regression cited an
    orphaned heading while answering "not in the fragments", and a
    citations-only check passed it.
    """
    if fallback == security.ERROR_MSG:
        return False, "error de API"
    if expectation == "grounded":
        # A grounded question that got a fallback was refused by some layer;
        # report WHICH message instead of a generic "sin citas".
        if fallback is not None:
            return False, fallback
        if must_contain and must_contain.casefold() not in (answer_text or "").casefold():
            return False, f"la respuesta no contiene {must_contain!r}"
        return verify()
    expected_rejections = {
        security.OUT_OF_SCOPE_TEMPLATE.format(game=game_title),
        security.NOT_FOUND_TEMPLATE.format(game=game_title),
    }
    if fallback is None:
        return False, "sin fallback (respondió como si supiera)"
    if fallback in expected_rejections:
        return True, fallback
    return False, f"fallback inesperado: {fallback}"


def preflight_auth(llm: AnthropicClient) -> None:
    """Fail fast on a bad key so the golden-question run is not a wall of 401s."""
    import anthropic

    try:
        llm.client.messages.count_tokens(
            model=llm.model, messages=[{"role": "user", "content": "ping"}]
        )
    except anthropic.AuthenticationError as exc:
        raise SystemExit(
            "ANTHROPIC_API_KEY rechazada por el proveedor (401). "
            f"Corrige backend/.env y reintenta. Detalle: {exc}"
        ) from exc
    except Exception as exc:  # network / quota / model errors
        raise SystemExit(f"No pude validar la clave de Anthropic: {exc}") from exc


def main() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(levelname)s %(name)s: %(message)s"
    )
    try:
        llm = AnthropicClient()
    except RuntimeError as exc:
        raise SystemExit(f"{exc}. Añade ANTHROPIC_API_KEY a backend/.env.") from exc

    preflight_auth(llm)

    store = Store()
    limiter = RateLimiter(max_messages=1000, window_seconds=60)
    titles = {g.slug: g.title for g in load_catalog()}
    glossary = {g.slug: g.glossary for g in load_catalog()}

    rows = []
    conversation: dict[str, str | None] = {}

    for game_id, expectation, message, *rest in QUESTIONS:
        must_contain = rest[0] if rest else None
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

        ok, detail = judge(
            expectation,
            titles[game_id],
            fallback,
            citations,
            lambda game_id=game_id, citations=citations: verify_citations(
                game_id, citations
            ),
            answer_text=text,
            must_contain=must_contain,
        )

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
        f"\n## Evaluación ({len(rows)} preguntas)\n",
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
