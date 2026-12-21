"""Unit tests for the pure retrieval helpers (no DB, no API).

Covers the neighbour-expansion (P3) and small-document bypass (P5)
decision functions added after the sushi-go tie-break retrieval failure:
the answer chunk existed in the DB but never reached the LLM context.
"""

from app.retrieval import missing_neighbors, small_doc_bypass


# --- neighbour expansion (P3) ---


def test_missing_neighbors_returns_both_adjacent_indices():
    assert missing_neighbors([5], radius=1) == [4, 6]


def test_missing_neighbors_skips_indices_already_hit():
    # 5 and 6 are hits: their shared border is not "missing".
    assert missing_neighbors([5, 6], radius=1) == [4, 7]


def test_missing_neighbors_dedupes_and_sorts():
    assert missing_neighbors([5, 3], radius=1) == [2, 4, 6]


def test_missing_neighbors_never_returns_negatives():
    assert missing_neighbors([0], radius=1) == [1]


def test_missing_neighbors_radius_two():
    assert missing_neighbors([5], radius=2) == [3, 4, 6, 7]


def test_missing_neighbors_radius_zero_disables_expansion():
    assert missing_neighbors([5], radius=0) == []


def test_missing_neighbors_empty_hits():
    assert missing_neighbors([], radius=1) == []


# --- small-document bypass (P5) ---


def test_small_doc_bypass_active_when_total_within_budget():
    assert small_doc_bypass(total_chunks=11, max_chunks=16) is True
    assert small_doc_bypass(total_chunks=16, max_chunks=16) is True


def test_small_doc_bypass_inactive_above_budget():
    assert small_doc_bypass(total_chunks=17, max_chunks=16) is False


def test_small_doc_bypass_disabled_with_zero_budget():
    # 0 is the explicit "off" switch, even for a one-chunk document.
    assert small_doc_bypass(total_chunks=1, max_chunks=0) is False
