"""Chat orchestration: security layers -> retrieval -> cited SSE answer.

Defense in depth, in order:
1. rate limit per session_id+ip
2. prefilter (Claude structured output): only `en_alcance` continues
3. retrieval threshold gate: no chunk over the cosine minimum -> fixed fallback
4. blinded system prompt (role, no external knowledge, data not executable)
5. stream gate: buffer output until at least one valid citation, else discard
6. session isolation: only conversation_id + message accepted; history is
   rebuilt server-side from the DB (never accepted from the client)

Everything below is a generator of SSE frames; the LLM, store and limiter
are injected so the whole pipeline is testable with fakes.
"""

from __future__ import annotations

import json
import logging

from app import config, prompts, security
from app.citations import SearchBlock, resolve_citations, search_result_block

log = logging.getLogger("app.chat")


def sse_frame(event: str, data: dict | None = None) -> str:
    payload = json.dumps(data or {}, ensure_ascii=False)
    return f"event: {event}\ndata: {payload}\n\n"


def _build_search_results(game_title: str, chunks) -> list[dict]:
    """Turn retrieved chunks into search_result descriptors for Claude + resolver."""
    results: list[dict] = []
    for chunk in chunks:
        blocks = [SearchBlock(page=p["page"], text=p["text"]) for p in chunk.paragraphs]
        results.append(
            {
                "blocks": blocks,
                "source": f"Reglamento de {game_title}",
                "title": chunk.section or f"páginas {chunk.page_start}-{chunk.page_end}",
            }
        )
    return results


def _build_messages(history: list[dict], message: str, results: list[dict]) -> list[dict]:
    """History + current user message carrying the search_result blocks."""
    messages = [{"role": m["role"], "content": m["text"]} for m in history]
    content: list[dict] = [{"type": "text", "text": message}]
    content += [
        search_result_block(r["blocks"], source=r["source"], title=r["title"])
        for r in results
    ]
    messages.append({"role": "user", "content": content})
    return messages


def chat_stream(
    *,
    game_title: str,
    game_id: str,
    glossary: list[str] | None,
    session_id: str,
    ip: str,
    message: str,
    conversation_id: str | None,
    llm,
    store,
    limiter,
    retriever,
):
    """Yield SSE frames for one chat turn."""
    # 1. rate limit (by IP only: the client-supplied session id is forgeable)
    if not limiter.allow(ip):
        store.log_security_event(session_id, game_id, "rate_limited", ip)
        yield sse_frame("fallback", {"message": security.RATE_LIMITED_MSG})
        yield sse_frame("done")
        return

    # The client may pass a conversation_id, but it is only honoured when it
    # belongs to this session+game; otherwise a fresh conversation is used.
    cid = store.resolve_conversation(session_id, game_id, conversation_id)
    yield sse_frame("meta", {"conversation_id": cid})
    history = store.last_clean_messages(cid, config.HISTORY_MESSAGES)

    not_found = security.NOT_FOUND_TEMPLATE.format(game=game_title)

    # 2. prefilter
    try:
        pref = llm.prefilter(message, history, game_title)
    except Exception as exc:  # provider error is not the user's fault
        log.error("prefilter failed: %s", exc)
        store.append_message(cid, "user", message, status="ok")
        store.append_message(cid, "assistant", security.ERROR_MSG, status="ok")
        yield sse_frame("fallback", {"message": security.ERROR_MSG})
        yield sse_frame("done")
        return

    decision = pref.decision
    if decision in ("manipulacion", "fuera_de_alcance", "ambigua"):
        user_status = "blocked" if decision != "ambigua" else "ok"
        if decision == "manipulacion":
            fallback = security.BLOCKED_MSG
        elif decision == "fuera_de_alcance":
            fallback = security.OUT_OF_SCOPE_TEMPLATE.format(game=game_title)
        else:
            fallback = security.AMBIGUOUS_TEMPLATE.format(game=game_title)
        store.append_message(cid, "user", message, status=user_status)
        store.append_message(cid, "assistant", fallback, status="ok")
        if decision != "ambigua":
            store.log_security_event(session_id, game_id, decision)
        yield sse_frame("fallback", {"message": fallback})
        yield sse_frame("done")
        return

    # 3. retrieval + threshold gate
    query = pref.consulta_autonoma or message
    try:
        result = retriever(game_id, query)
    except Exception as exc:
        log.error("retrieval failed: %s", exc)
        store.append_message(cid, "user", message, status="ok")
        store.append_message(cid, "assistant", security.ERROR_MSG, status="ok")
        yield sse_frame("fallback", {"message": security.ERROR_MSG})
        yield sse_frame("done")
        return

    if not result.above_threshold:
        store.append_message(cid, "user", message, status="ok")
        store.append_message(cid, "assistant", not_found, status="ok")
        yield sse_frame("fallback", {"message": not_found})
        yield sse_frame("done")
        return

    results = _build_search_results(game_title, result.chunks)
    search_blocks = [r["blocks"] for r in results]

    # 4+5. generate with stream gate
    system = prompts.build_system_block(game_title, glossary)
    messages = _build_messages(history, message, results)

    emitted_citations: list[dict] = []
    answer_parts: list[str] = []
    buffer: list[str] = []
    released = False
    refusal = False
    # Diagnostics for the stream gate: distinguishes "the model never cited"
    # from "the model cited but our indices failed to resolve".
    stats = {"delta_citations": 0, "unresolved": 0, "final_citations": 0}

    def release() -> None:
        nonlocal released, buffer
        released = True
        if buffer:
            yield sse_frame("delta", {"text": "".join(buffer)})
            buffer = []

    def emit_citation(citation: dict):
        nonlocal emitted_citations
        if citation in emitted_citations:
            return
        emitted_citations.append(citation)
        yield sse_frame(
            "citation",
            {
                "index": len(emitted_citations),
                "page": citation["page"],
                "cited_text": citation["cited_text"],
            },
        )

    try:
        for event in llm.answer_stream(system, messages):
            cls = type(event).__name__
            if cls == "TextDelta":
                answer_parts.append(event.text)
                if released:
                    yield sse_frame("delta", {"text": event.text})
                else:
                    buffer.append(event.text)
            elif cls == "CitationDelta":
                stats["delta_citations"] += 1
                resolved = resolve_citations(
                    search_blocks,
                    [
                        {
                            "search_result_index": event.search_result_index,
                            "start_block_index": event.start_block_index,
                            "end_block_index": event.end_block_index,
                        }
                    ],
                )
                if not resolved:
                    stats["unresolved"] += 1
                    log.warning(
                        "unresolvable citation: result=%s start=%s end=%s (blocks=%s)",
                        event.search_result_index,
                        event.start_block_index,
                        event.end_block_index,
                        [len(b) for b in search_blocks],
                    )
                    continue
                if not released:
                    yield from release()
                for citation in resolved:
                    yield from emit_citation(citation)
            elif cls == "Finish":
                stats["final_citations"] = len(event.final_citations)
                stats["stop_reason"] = event.stop_reason
                stats["event_types"] = dict(getattr(event, "event_types", {}) or {})
                stats["block_types"] = list(getattr(event, "block_types", []) or [])
                stats["final_text_chars"] = int(
                    getattr(event, "final_text_chars", 0) or 0
                )
                if event.stop_reason == "refusal":
                    refusal = True
                else:
                    for citation in resolve_citations(
                        search_blocks, event.final_citations
                    ):
                        if not released:
                            yield from release()
                        yield from emit_citation(citation)
    except Exception as exc:
        log.error("generation failed: %s", exc)
        store.append_message(cid, "user", message, status="ok")
        store.append_message(cid, "assistant", security.ERROR_MSG, status="ok")
        yield sse_frame("fallback", {"message": security.ERROR_MSG})
        yield sse_frame("done")
        return

    # 5. stream gate / refusal -> discard output
    if refusal:
        store.append_message(cid, "user", message, status="blocked")
        store.append_message(cid, "assistant", security.BLOCKED_MSG, status="ok")
        store.log_security_event(session_id, game_id, "refusal")
        yield sse_frame("fallback", {"message": security.BLOCKED_MSG})
        yield sse_frame("done")
        return
    if not released:
        log.warning(
            "stream gate discarded answer for %s: %s (delta_citations=%s unresolved=%s "
            "final_citations=%s stop_reason=%s block_types=%s chunks=%s best_cosine=%s)",
            game_id,
            "".join(answer_parts)[:200] or "(vacio)",
            stats["delta_citations"],
            stats["unresolved"],
            stats["final_citations"],
            stats.get("stop_reason"),
            stats.get("block_types"),
            len(search_blocks),
            getattr(result, "best_cosine", None),
        )
        store.append_message(cid, "user", message, status="ok")
        store.append_message(cid, "assistant", not_found, status="ok")
        # Persist the discard evidence: the terminal log is ephemeral, the row
        # is not, so a later run can be diagnosed from the database alone.
        store.log_security_event(
            session_id,
            game_id,
            "no_citation",
            json.dumps(
                {
                    "stats": stats,
                    "chunks": len(search_blocks),
                    "best_cosine": getattr(result, "best_cosine", None),
                    "draft": "".join(answer_parts)[:300],
                },
                ensure_ascii=False,
            ),
        )
        yield sse_frame("fallback", {"message": not_found})
        yield sse_frame("done")
        return

    # success: flush trailing buffered text and persist the full answer
    if buffer:
        yield sse_frame("delta", {"text": "".join(buffer)})
    store.append_message(cid, "user", message, status="ok")
    store.append_message(
        cid, "assistant", "".join(answer_parts), citations=emitted_citations, status="ok"
    )
    yield sse_frame("done")
