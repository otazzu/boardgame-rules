"""Unit tests for the LLM seam's citation extraction (no network)."""

from types import SimpleNamespace

import anthropic
import httpx2

from app.llm import AnthropicClient


def bad_request(message: str) -> anthropic.BadRequestError:
    return anthropic.BadRequestError(
        message,
        response=httpx2.Response(
            400, request=httpx2.Request("POST", "http://localhost/messages")
        ),
        body=None,
    )


def message_with(citation):
    return SimpleNamespace(
        content=[SimpleNamespace(type="text", citations=[citation])]
    )


def test_missing_end_block_index_defaults_to_start_plus_one():
    """A streamed citation may omit end_block_index; defaulting to 0 drops it."""
    out = AnthropicClient._extract_citations(
        message_with(
            SimpleNamespace(
                type="search_result_location", search_result_index=0, start_block_index=2
            )
        )
    )
    assert out == [
        {"search_result_index": 0, "start_block_index": 2, "end_block_index": 3}
    ]


def test_explicit_end_block_index_is_preserved():
    out = AnthropicClient._extract_citations(
        message_with(
            SimpleNamespace(
                type="search_result_location",
                search_result_index=1,
                start_block_index=0,
                end_block_index=2,
            )
        )
    )
    assert out[0] == {
        "search_result_index": 1,
        "start_block_index": 0,
        "end_block_index": 2,
    }


def test_non_search_result_citations_are_ignored():
    out = AnthropicClient._extract_citations(
        message_with(
            SimpleNamespace(type="char_location", document_index=0, cited_text="x")
        )
    )
    assert out == []


class FakeStream:
    def __init__(self, events, final):
        self._events = events
        self._final = final

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def __iter__(self):
        return iter(self._events)

    def get_final_message(self):
        return self._final


def test_answer_stream_records_event_and_block_diagnostics():
    events = [
        SimpleNamespace(
            type="content_block_start",
            content_block=SimpleNamespace(type="thinking"),
        ),
        SimpleNamespace(
            type="content_block_delta",
            delta=SimpleNamespace(type="thinking_delta", thinking="hm"),
        ),
        SimpleNamespace(
            type="content_block_start",
            content_block=SimpleNamespace(type="text"),
        ),
        SimpleNamespace(
            type="content_block_delta",
            delta=SimpleNamespace(type="text_delta", text="hola"),
        ),
    ]
    final = SimpleNamespace(
        content=[SimpleNamespace(type="text", text="hola", citations=[])],
        usage=SimpleNamespace(input_tokens=1, output_tokens=2),
        stop_reason="max_tokens",
    )
    seen = []
    client = AnthropicClient(api_key="test")
    client.client = SimpleNamespace(
        messages=SimpleNamespace(
            stream=lambda **kwargs: seen.append(kwargs) or FakeStream(events, final)
        )
    )

    out = list(client.answer_stream([], []))

    assert seen[0]["thinking"] == {"type": "disabled"}
    assert out[0].text == "hola"
    finish = out[-1]
    assert finish.usage == {"input_tokens": 1, "output_tokens": 2}
    assert finish.stop_reason == "max_tokens"
    assert finish.block_types == ["thinking", "text"]
    assert finish.final_text_chars == 4
    assert finish.event_types["content_block_start"] == 2
    assert finish.event_types["content_block_delta"] == 2


def test_answer_stream_retries_without_thinking_when_rejected():
    calls = []

    def stream(**kwargs):
        calls.append(kwargs)
        if "thinking" in kwargs:
            raise bad_request("messages.thinking: unsupported for this model")
        return FakeStream([], SimpleNamespace(content=[], usage=None, stop_reason="end_turn"))

    client = AnthropicClient(api_key="test")
    client.client = SimpleNamespace(messages=SimpleNamespace(stream=stream))

    out = list(client.answer_stream([], []))

    assert len(calls) == 2
    assert calls[0]["thinking"] == {"type": "disabled"}
    assert "thinking" not in calls[1]
    assert out[-1].stop_reason == "end_turn"


def test_prefilter_disables_thinking_and_falls_back():
    calls = []

    def create(**kwargs):
        calls.append(kwargs)
        if "thinking" in kwargs:
            raise bad_request("messages.thinking: unsupported for this model")
        return SimpleNamespace(
            content=[
                SimpleNamespace(
                    type="tool_use",
                    input={
                        "decision": "en_alcance",
                        "consulta_autonoma": "¿cuántas partes tiene un turno?",
                    },
                )
            ]
        )

    client = AnthropicClient(api_key="test")
    client.client = SimpleNamespace(messages=SimpleNamespace(create=create))

    result = client.prefilter("q", [], "Catan")

    assert calls[0]["thinking"] == {"type": "disabled"}
    assert "thinking" not in calls[1]
    assert result.decision == "en_alcance"
