"""Unit tests for the LLM seam's citation extraction (no network)."""

from types import SimpleNamespace

from app.llm import AnthropicClient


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
