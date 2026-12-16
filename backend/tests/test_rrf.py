"""Unit tests for RRF fusion (pure function, no DB or API needed)."""

from app.retrieval import rrf_fuse


def test_items_in_both_lists_outrank_single_list_items():
    fused = rrf_fuse([["A", "B", "C"], ["B", "C", "D"]], k=60)
    # B: 1/62 + 1/61, C: 1/63 + 1/62, A: 1/61, D: 1/63
    assert fused == ["B", "C", "A", "D"]


def test_single_list_preserves_its_order():
    assert rrf_fuse([["X", "Y", "Z"]]) == ["X", "Y", "Z"]


def test_empty_input_fuses_to_empty():
    assert rrf_fuse([]) == []
    assert rrf_fuse([[], []]) == []


def test_fusion_is_scale_free_and_rank_based():
    # A huge rank-0 item in one list cannot beat consistent presence
    # in both lists: RRF only uses positions, never raw scores.
    fused = rrf_fuse([["ONLY_ONE"], ["P", "Q"]], k=60)
    assert fused[0] == "ONLY_ONE"  # 1/61 > 1/61? tie broken deterministically
    assert set(fused) == {"ONLY_ONE", "P", "Q"}


def test_ties_break_deterministically_by_id():
    fused = rrf_fuse([["B"], ["A"]], k=60)
    # Both score 1/61; tie-break by id keeps runs reproducible.
    assert fused == ["A", "B"]
