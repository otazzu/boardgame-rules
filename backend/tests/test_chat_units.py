"""Pipeline tests for chat orchestration using fakes (no network, no DB)."""

import json

from app import security
from app.chat import chat_stream, sse_frame
from app.llm import CitationDelta, Finish, PrefilterResult, TextDelta
from app.retrieval import HybridResult, RetrievedChunk
from app.security import RateLimiter


def chunk(page=3, text="Cada turno se divide en 3 partes."):
    return RetrievedChunk(
        id=1,
        game_id="catan",
        chunk_index=0,
        text=text,
        paragraphs=[{"page": page, "index": 1, "text": text}],
        section=None,
        page_start=page,
        page_end=page,
        cosine=0.6,
    )


class FakeStore:
    def __init__(self):
        self.messages = []
        self.security = []
        self.security_details = []
        self._owned = set()  # (session_id, game_id, conversation_id)
        self._counter = 0

    def _next(self):
        self._counter += 1
        return f"conv-{self._counter}"

    def resolve_conversation(self, session_id, game_id, conversation_id):
        if conversation_id and (session_id, game_id, conversation_id) in self._owned:
            return conversation_id
        cid = self._next()
        self._owned.add((session_id, game_id, cid))
        return cid

    def reset(self, session_id, game_id):
        cid = self._next()
        self._owned.add((session_id, game_id, cid))
        return cid

    def append_message(self, cid, role, text, citations=None, status="ok"):
        self.messages.append(
            {"cid": cid, "role": role, "text": text, "citations": citations, "status": status}
        )

    def last_clean_messages(self, cid, limit):
        clean = [m for m in self.messages if m["cid"] == cid and m["status"] == "ok"]
        return [{"role": m["role"], "text": m["text"]} for m in clean[-limit:]]

    def log_security_event(self, session_id, game_id, kind, detail=""):
        self.security.append(kind)
        self.security_details.append((kind, detail))


class FakeLLM:
    def __init__(self, decision="en_alcance", consulta="consulta", events=None):
        self.decision = decision
        self.consulta = consulta
        self.events = events or []
        self.prefilter_calls = []
        self.answer_calls = []

    def prefilter(self, message, history, game_title=""):
        self.prefilter_calls.append((message, history, game_title))
        return PrefilterResult(self.decision, self.consulta)

    def answer_stream(self, system, messages):
        self.answer_calls.append((system, messages))
        yield from self.events


def parse_frames(frames):
    out = []
    for frame in frames:
        event = None
        data = {}
        for line in frame.strip().split("\n"):
            if line.startswith("event:"):
                event = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data = json.loads(line.split(":", 1)[1].strip())
        out.append((event, data))
    return out


def run(decision="en_alcance", above=True, events=None, deny=False, consulta="q", llm=None):
    store = FakeStore()
    llm = llm or FakeLLM(decision=decision, consulta=consulta, events=events)
    limiter = RateLimiter(max_messages=0 if deny else 10, window_seconds=60)
    result = HybridResult(chunks=[chunk()] if above else [], best_cosine=0.6 if above else 0.1, above_threshold=above)
    frames = list(
        chat_stream(
            game_title="Catan",
            game_id="catan",
            glossary=None,
            session_id="s1",
            ip="1.2.3.4",
            message="¿Cuántas partes tiene un turno?",
            conversation_id=None,
            llm=llm,
            store=store,
            limiter=limiter,
            retriever=lambda g, q: result,
        )
    )
    return parse_frames(frames), store, llm


def test_successful_stream_with_citation():
    events = [
        TextDelta("Un turno "),
        CitationDelta(0, 0, 1),
        TextDelta("tiene 3 partes."),
        Finish("end_turn", {}, []),
    ]
    frames, store, llm = run(events=events)
    assert [f[0] for f in frames] == ["meta", "delta", "citation", "delta", "done"]
    assert frames[2] == (
        "citation",
        {
            "index": 1,
            "page": 3,
            "cited_text": "Cada turno se divide en 3 partes.",
            "order": 1,
        },
    )
    assistant = [m for m in store.messages if m["role"] == "assistant"][0]
    assert assistant["text"] == "Un turno tiene 3 partes."
    assert assistant["citations"] == [
        {
            "page": 3,
            "cited_text": "Cada turno se divide en 3 partes.",
            "order": 1,
        }
    ]
    assert assistant["status"] == "ok"


def test_below_threshold_returns_fixed_not_found():
    frames, store, llm = run(above=False)
    assert [f[0] for f in frames] == ["meta", "fallback", "done"]
    assert frames[1][1]["message"] == security.NOT_FOUND_TEMPLATE.format(game="Catan")
    assert llm.answer_calls == []  # LLM never invoked


def test_manipulation_is_blocked_before_retrieval():
    frames, store, llm = run(decision="manipulacion")
    assert frames[1][1]["message"] == security.BLOCKED_MSG
    user = [m for m in store.messages if m["role"] == "user"][0]
    assert user["status"] == "blocked"
    assert "manipulacion" in store.security
    assert llm.answer_calls == []


def test_refusal_is_treated_as_blocked():
    frames, store, _ = run(events=[TextDelta("no."), Finish("refusal", {}, [])])
    assert frames[1][1]["message"] == security.BLOCKED_MSG
    assert "refusal" in store.security
    assert [m for m in store.messages if m["role"] == "user"][0]["status"] == "blocked"


def test_stream_without_citation_is_discarded():
    frames, store, _ = run(events=[TextDelta("sin cita."), Finish("end_turn", {}, [])])
    assert frames[1][1]["message"] == security.NOT_FOUND_TEMPLATE.format(game="Catan")
    assert "no_citation" in store.security
    assert all(f[0] != "citation" for f in frames)


def test_discarded_answer_is_persisted_for_diagnosis():
    """The discard evidence must survive in the DB, not only in a terminal log."""
    import json as _json

    _, store, _ = run(events=[TextDelta("respuesta sin citar."), Finish("end_turn", {}, [])])
    detail = dict(store.security_details)["no_citation"]
    payload = _json.loads(detail)
    assert payload["draft"] == "respuesta sin citar."
    assert payload["stats"]["delta_citations"] == 0
    assert payload["stats"]["unresolved"] == 0
    assert payload["stats"]["final_citations"] == 0
    assert payload["stats"]["stop_reason"] == "end_turn"
    assert payload["chunks"] == 1


def test_discard_diagnostics_record_stop_reason_and_block_types():
    """Separate 'no text at all' (thinking/max_tokens) from 'text, no citation'."""
    events = [
        Finish(
            "max_tokens",
            {},
            [],
            event_types={"content_block_start": 1, "content_block_delta": 3},
            block_types=["thinking"],
            final_text_chars=0,
        )
    ]
    _, store, _ = run(events=events)
    payload = json.loads(dict(store.security_details)["no_citation"])
    assert payload["stats"]["stop_reason"] == "max_tokens"
    assert payload["stats"]["block_types"] == ["thinking"]
    assert payload["stats"]["final_text_chars"] == 0
    assert payload["stats"]["event_types"]["content_block_delta"] == 3


def test_rate_limited_is_rejected_without_persisting():
    frames, store, _ = run(deny=True)
    assert frames[0][1]["message"] == security.RATE_LIMITED_MSG
    assert store.messages == []
    assert "rate_limited" in store.security


def test_history_is_rebuilt_from_store_not_client():
    store = FakeStore()
    store._owned.add(("s1", "catan", "conv-1"))
    store.messages.append({"cid": "conv-1", "role": "user", "text": "previo", "citations": None, "status": "ok"})
    llm = FakeLLM(events=[TextDelta("x"), CitationDelta(0, 0, 1), Finish("end_turn", {}, [])])
    limiter = RateLimiter(10, 60)
    result = HybridResult(chunks=[chunk()], best_cosine=0.6, above_threshold=True)
    list(
        chat_stream(
            game_title="Catan", game_id="catan", glossary=None, session_id="s1",
            ip="1.2.3.4", message="¿y después?", conversation_id="conv-1",
            llm=llm, store=store, limiter=limiter, retriever=lambda g, q: result,
        )
    )
    # The prefilter saw the server-rebuilt history, and the generation sent
    # search_result blocks inside the current user message.
    assert llm.prefilter_calls[0][1] == [{"role": "user", "text": "previo"}]
    last_message = llm.answer_calls[0][1][-1]
    assert any(b.get("type") == "search_result" for b in last_message["content"])


def test_prefilter_receives_the_game_title():
    _, _, llm = run()
    assert llm.prefilter_calls[0][2] == "Catan"


def test_transient_provider_error_does_not_persist_the_turn():
    """A failed send stays retryable: nothing is stored, so a retry does not
    duplicate the user message or leave an error reply in the history."""
    class FailingPrefilter(FakeLLM):
        def prefilter(self, *a, **k):
            raise RuntimeError("network down")

    frames, store, _ = run(llm=FailingPrefilter())
    assert [f[0] for f in frames] == ["meta", "fallback", "done"]
    assert frames[1][1]["message"] == security.ERROR_MSG
    assert store.messages == []

    class FailingStream(FakeLLM):
        def answer_stream(self, system, messages):
            raise RuntimeError("network down")
            yield  # pragma: no cover

    frames, store, _ = run(llm=FailingStream())
    assert frames[1][1]["message"] == security.ERROR_MSG
    assert store.messages == []


def test_foreign_conversation_id_is_not_trusted():
    store = FakeStore()
    store._owned.add(("victim", "catan", "conv-victim"))
    store.messages.append(
        {"cid": "conv-victim", "role": "user", "text": "secreto", "citations": None, "status": "ok"}
    )
    llm = FakeLLM(events=[TextDelta("x"), CitationDelta(0, 0, 1), Finish("end_turn", {}, [])])
    limiter = RateLimiter(10, 60)
    result = HybridResult(chunks=[chunk()], best_cosine=0.6, above_threshold=True)
    frames = list(
        chat_stream(
            game_title="Catan", game_id="catan", glossary=None, session_id="atacante",
            ip="9.9.9.9", message="hola", conversation_id="conv-victim",
            llm=llm, store=store, limiter=limiter, retriever=lambda g, q: result,
        )
    )
    parsed = parse_frames(frames)
    meta = [d for e, d in parsed if e == "meta"][0]
    assert meta["conversation_id"] != "conv-victim"  # fresh conversation
    assert llm.prefilter_calls[0][1] == []  # no foreign history leaked


def test_sse_frame_format_matches_frontend_parser():
    frame = sse_frame("citation", {"index": 1, "page": 3, "cited_text": "x"})
    assert frame == 'event: citation\ndata: {"index": 1, "page": 3, "cited_text": "x"}\n\n'
