"""Deterministic citation resolution.

Claude returns citations as `search_result_location` objects with
`search_result_index` (0-based among the search_result blocks), and
`start_block_index` / `end_block_index` (0-based, start inclusive, end
exclusive) indexing into that result's `content` array. We map those
indices back to the exact `page` and `cited_text` from our own chunks,
so the citation is always ours, never Claude's paraphrase.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class SearchBlock:
    """One citable unit (a paragraph) inside a search_result block."""

    page: int
    text: str
    # 1-based reading order of the paragraph within its page. Citations
    # carry it so the UI can order same-page badges top-to-bottom.
    order: int | None = None


def search_result_block(blocks: list[SearchBlock], *, source: str, title: str) -> dict:
    """Build an Anthropic `search_result` content block with citations on."""
    return {
        "type": "search_result",
        "source": source,
        "title": title,
        "content": [{"type": "text", "text": b.text} for b in blocks],
        "citations": {"enabled": True},
    }


def resolve_citations(
    search_results: list[list[SearchBlock]], citations: list[dict]
) -> list[dict]:
    """Resolve raw Claude citations to `[{"page": int, "cited_text": str}]`.

    `search_results` is ordered as passed to the model (index 0 is the first
    search_result block); each entry lists its content blocks (paragraphs).
    """
    resolved: list[dict] = []
    seen: set[tuple[int, str]] = set()
    for citation in citations:
        result_idx = int(citation.get("search_result_index", 0))
        start = int(citation.get("start_block_index", 0))
        end = int(citation.get("end_block_index", start + 1))
        if not 0 <= result_idx < len(search_results):
            continue
        blocks = search_results[result_idx]
        start = max(0, start)
        end = min(len(blocks), end)
        if start >= end:
            continue
        # Group the cited range into contiguous page segments: a chunk may
        # span two pages, and a citation concatenating paragraphs from
        # different pages would match no single page's text (it fails the
        # evaluator's verification and cannot be highlighted in the viewer).
        segments: list[tuple[int, list[SearchBlock]]] = []
        for b in blocks[start:end]:
            if segments and segments[-1][0] == b.page:
                segments[-1][1].append(b)
            else:
                segments.append((b.page, [b]))
        for page, page_blocks in segments:
            cited_text = "\n".join(block.text for block in page_blocks).strip()
            if not cited_text:
                continue
            key = (page, cited_text)
            if key in seen:
                continue
            seen.add(key)
            citation = {"page": page, "cited_text": cited_text}
            order = page_blocks[0].order
            if order is not None:
                citation["order"] = order
            resolved.append(citation)
    return resolved


def sort_citations(citations: list[dict]) -> list[dict]:
    """Canonical order: by page, then top-to-bottom paragraph order.

    Citations without `order` keep their relative position at the end of
    their page, so legacy data never jumps ahead of ordered citations.
    """
    return sorted(
        citations,
        key=lambda c: (
            int(c.get("page", 0)),
            c.get("order") is None,
            c.get("order") if c.get("order") is not None else 0,
        ),
    )


def order_from_paragraphs(cited_text: str, paragraphs: list[dict]) -> int | None:
    """Find the page-local paragraph index whose text opens a citation.

    Used to backfill `order` for citations stored before the field existed
    (old conversations in the database), without calling any LLM API.
    """
    text = cited_text.strip()
    if not text:
        return None
    ordered = sorted(paragraphs, key=lambda p: p.get("index", 0))
    for paragraph in ordered:
        ptext = str(paragraph.get("text", "")).strip()
        if not ptext or not text.startswith(ptext):
            continue
        index = paragraph.get("index")
        if isinstance(index, (int, float)):
            return int(index)
    return None
