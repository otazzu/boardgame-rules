"""Unit tests for deterministic citation resolution (no API, no DB)."""

from app.citations import (
    SearchBlock,
    order_from_paragraphs,
    resolve_citations,
    search_result_block,
    sort_citations,
)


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


def test_cross_page_range_splits_into_one_citation_per_page():
    # A chunk may span two pages; a citation concatenating paragraphs from
    # different pages matches no single page's text (it fails verification
    # and cannot be highlighted in the viewer), so it resolves as one
    # citation per contiguous page segment.
    results = [
        [
            SearchBlock(page=1, text="Cómo perder: el equipo pierde al instante si:"),
            SearchBlock(page=2, text="Sin cubos: no quedan suficientes en la reserva."),
        ]
    ]
    resolved = resolve_citations(
        results,
        [{"search_result_index": 0, "start_block_index": 0, "end_block_index": 2}],
    )
    assert resolved == [
        {"page": 1, "cited_text": "Cómo perder: el equipo pierde al instante si:"},
        {"page": 2, "cited_text": "Sin cubos: no quedan suficientes en la reserva."},
    ]


def test_single_page_ranges_are_unchanged_by_page_grouping():
    # Explicit guard: the page-segment grouping must not alter the common
    # single-page multi-block citation.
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


def test_citation_carries_paragraph_order_when_known():
    results = [
        [
            SearchBlock(page=7, text="Coloca el marcador.", order=26),
            SearchBlock(page=7, text="Baraja el mazo.", order=28),
        ]
    ]
    resolved = resolve_citations(
        results,
        [{"search_result_index": 0, "start_block_index": 1, "end_block_index": 2}],
    )
    assert resolved == [
        {"page": 7, "cited_text": "Baraja el mazo.", "order": 28}
    ]


def test_sort_citations_orders_by_page_then_paragraph():
    citations = [
        {"page": 7, "order": 3, "cited_text": "b)"},
        {"page": 7, "order": 5, "cited_text": "continuación"},
        {"page": 9, "order": 4, "cited_text": "otra página"},
        {"page": 7, "order": 1, "cited_text": "a)"},
        {"page": 6, "order": 11, "cited_text": "página anterior"},
    ]
    assert [c["cited_text"] for c in sort_citations(citations)] == [
        "página anterior",
        "a)",
        "b)",
        "continuación",
        "otra página",
    ]


def test_sort_citations_keeps_legacy_citations_after_ordered_ones_on_page():
    citations = [
        {"page": 7, "cited_text": "sin orden primero"},
        {"page": 7, "order": 2, "cited_text": "ordenada"},
        {"page": 7, "cited_text": "sin orden segundo"},
    ]
    assert [c["cited_text"] for c in sort_citations(citations)] == [
        "ordenada",
        "sin orden primero",
        "sin orden segundo",
    ]


def test_order_from_paragraphs_matches_the_first_paragraph():
    paragraphs = [
        {"page": 23, "index": 26, "text": "Para los Cazadores, morir es..."},
        {"page": 23, "index": 28, "text": "reunidos para mejorar."},
        {"page": 23, "index": 29, "text": "Tanto si el jugador envía..."},
    ]
    assert order_from_paragraphs("reunidos para mejorar. Pero...", paragraphs) == 28
    assert order_from_paragraphs("No existe en la página.", paragraphs) is None
    assert order_from_paragraphs("", paragraphs) is None


def test_search_result_block_shape():
    block = search_result_block(
        [SearchBlock(page=1, text="hola")], source="reglas", title="pág 1"
    )
    assert block["type"] == "search_result"
    assert block["citations"] == {"enabled": True}
    assert block["content"] == [{"type": "text", "text": "hola"}]
