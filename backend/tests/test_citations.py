"""Unit tests for deterministic citation resolution (no API, no DB)."""

from app.citations import SearchBlock, resolve_citations, search_result_block


def blocks():
    return [
        [SearchBlock(page=3, text="Cada turno se divide en 3 partes.")],
        [SearchBlock(page=7, text="Coloca el marcador en la casilla 0."),
         SearchBlock(page=7, text="Baraja el mazo de infección.")],
    ]


def test_single_block_citation_resolves_to_page_and_text():
    resolved = resolve_citations(
        blocks(),
        [{"search_result_index": 0, "start_block_index": 0, "end_block_index": 1}],
    )
    assert resolved == [{"page": 3, "cited_text": "Cada turno se divide en 3 partes."}]


def test_multi_block_range_concatenates():
    resolved = resolve_citations(
        blocks(),
        [{"search_result_index": 1, "start_block_index": 0, "end_block_index": 2}],
    )
    assert resolved == [
        {
            "page": 7,
            "cited_text": "Coloca el marcador en la casilla 0.\nBaraja el mazo de infección.",
        }
    ]


def test_out_of_range_indices_are_skipped():
    assert resolve_citations(
        blocks(),
        [{"search_result_index": 5, "start_block_index": 0, "end_block_index": 1}],
    ) == []
    assert resolve_citations(
        blocks(),
        [{"search_result_index": 0, "start_block_index": 2, "end_block_index": 3}],
    ) == []


def test_empty_range_is_skipped():
    assert resolve_citations(
        blocks(),
        [{"search_result_index": 0, "start_block_index": 0, "end_block_index": 0}],
    ) == []


def test_duplicate_citations_are_deduplicated():
    citation = {"search_result_index": 0, "start_block_index": 0, "end_block_index": 1}
    resolved = resolve_citations(blocks(), [citation, citation])
    assert len(resolved) == 1


def test_search_result_block_shape():
    block = search_result_block(
        [SearchBlock(page=1, text="hola")], source="reglas", title="pág 1"
    )
    assert block["type"] == "search_result"
    assert block["citations"] == {"enabled": True}
    assert block["content"] == [{"type": "text", "text": "hola"}]
