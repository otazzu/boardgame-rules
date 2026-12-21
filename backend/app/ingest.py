"""Idempotent rulebook ingestion CLI.

Usage: `uv run python -m app.ingest`

Reads data/rulebooks/catalog.json, extracts text from every new or
modified PDF (fingerprinted by SHA-256) with PyMuPDF, groups paragraphs
into chunks, embeds them with text-embedding-3-large (1536 dims) and
upserts PostgreSQL without duplicating rows.

Extraction preserves reading order in multi-column rulebooks and
filters (and logs) suspicious hidden text before indexing.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import re
import statistics
import sys
from dataclasses import dataclass, field
from pathlib import Path

import openai
import pymupdf

from app import config
from app.catalog import load_entries, rulebook_path
from app.db import connect, ensure_schema

log = logging.getLogger("app.ingest")

# --- chunking policy ---
MAX_CHUNK_CHARS = 1200  # ~300 tokens; keeps search_result blocks focused
MAX_CHUNK_PAGES = 2  # a chunk never spans more than two pages

# --- hidden-text policy (backend.md seguridad de ingesta) ---
TINY_FONT_PT = 4.0
BOUNDS_TOLERANCE_PT = 1.0

# PostgreSQL text/jsonb columns reject NUL (0x00) bytes, and PDFs often
# encode bullet glyphs as U+0000. Control characters are stripped at the
# extraction boundary so no INSERT can ever see them; \t, \n and \r are
# kept (the whitespace normaliser handles them afterwards).
CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

# Invisible text = glyphs whose colour matches the page behind them.
# Modern rulebooks put WHITE text on DARK panels, so a light colour alone
# proves nothing: the page is rendered once per page and the pixels
# behind the span are compared with the glyph colour instead.
LIGHT_COLOUR_MIN = 0xE0  # per channel: glyphs this light can vanish on white
RENDER_DPI = 72  # 1 px per pt, so span bboxes map directly to pixels
CONTRAST_MIN_DIFF = 24  # per-channel difference that counts as visible


def sanitize_text(text: str) -> str:
    """Remove control characters PostgreSQL cannot store (NUL included)."""
    return CONTROL_CHARS.sub("", text)


def _rgb(color: int) -> tuple[int, int, int]:
    return ((color >> 16) & 0xFF, (color >> 8) & 0xFF, color & 0xFF)


def _is_light_colour(color: int) -> bool:
    """Light glyphs are the only ones that can vanish on a white page."""
    r, g, b = _rgb(color)
    return min(r, g, b) >= LIGHT_COLOUR_MIN


def _has_contrast(pix, bbox, rgb, pad: float = 1.0) -> bool:
    """True when the rendered area shows pixels that differ from `rgb`."""
    irect = pix.irect  # (x0, y0, x1, y1) in page points
    scale = pix.width / max(1, irect[2] - irect[0])
    x0 = int((bbox[0] - pad - pix.x) * scale)
    y0 = int((bbox[1] - pad - pix.y) * scale)
    x1 = int((bbox[2] + pad - pix.x) * scale) + 1
    y1 = int((bbox[3] + pad - pix.y) * scale) + 1
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(pix.width, x1), min(pix.height, y1)
    samples, stride, n = pix.samples, pix.stride, pix.n
    for y in range(y0, y1):
        row = y * stride
        for x in range(x0, x1):
            i = row + x * n
            if (
                abs(samples[i] - rgb[0]) > CONTRAST_MIN_DIFF
                or abs(samples[i + 1] - rgb[1]) > CONTRAST_MIN_DIFF
                or abs(samples[i + 2] - rgb[2]) > CONTRAST_MIN_DIFF
            ):
                return True
    return False


@dataclass
class Paragraph:
    page: int  # 1-indexed
    index: int  # 1-indexed reading order within the page
    text: str
    section: str | None = None  # heading in effect, when detectable


@dataclass
class Chunk:
    text: str
    paragraphs: list[dict] = field(default_factory=list)
    section: str | None = None
    page_start: int = 0
    page_end: int = 0


def hidden_reason(span: dict, page_rect, pixmap_getter=None) -> str | None:
    """Return why a span is suspicious/hidden, or None when it is normal.

    `pixmap_getter` lazily renders the page. When it is provided, a light
    coloured span counts as hidden only if the rendered page shows no
    contrast behind it; white text on a dark panel is legitimate and kept.
    """
    size = float(span.get("size", 0.0))
    if 0 < size < TINY_FONT_PT:
        return "tiny_font"
    x0, y0, x1, y1 = span.get("bbox", (0, 0, 0, 0))
    if (
        x1 < page_rect.x0 - BOUNDS_TOLERANCE_PT
        or y1 < page_rect.y0 - BOUNDS_TOLERANCE_PT
        or x0 > page_rect.x1 + BOUNDS_TOLERANCE_PT
        or y0 > page_rect.y1 + BOUNDS_TOLERANCE_PT
    ):
        return "out_of_bounds"
    color = span.get("color", 0)
    if isinstance(color, int) and _is_light_colour(color):
        if pixmap_getter is None:
            return "background_color"  # cannot verify: stay conservative
        try:
            pix = pixmap_getter()
        except Exception:  # exotic pages can fail to render
            return "background_color"
        if not _has_contrast(pix, (x0, y0, x1, y1), _rgb(color)):
            return "background_color"
    return None


def order_blocks(blocks: list[dict], page_width: float) -> list[dict]:
    """Order text blocks in reading order, handling two-column layouts.

    Column assignment uses block coordinates (x0/x1 against the page
    centre); inside each column blocks are sorted by y0. Full-width
    blocks (headers/intros) go first.
    """
    left, right, spanning = [], [], []
    for b in blocks:
        x0, _, x1, _ = b["bbox"]
        width = x1 - x0
        if width > page_width * 0.6:
            spanning.append(b)
        elif x1 <= page_width * 0.52:
            left.append(b)
        elif x0 >= page_width * 0.48:
            right.append(b)
        else:
            spanning.append(b)

    by_y = lambda b: (b["bbox"][1], b["bbox"][0])  # noqa: E731
    if len(left) >= 2 and len(right) >= 2:
        return sorted(spanning, key=by_y) + sorted(left, key=by_y) + sorted(right, key=by_y)
    return sorted(blocks, key=by_y)


def extract_page(page, page_number: int, hidden_log: list[str]) -> list[Paragraph]:
    """Extract ordered paragraphs from one PDF page, dropping hidden text."""
    data = page.get_text("dict")
    page_pix = None

    def pixmap_getter():
        # Rendered at most once per page, and only when a light-coloured
        # span actually needs its background checked.
        nonlocal page_pix
        if page_pix is None:
            page_pix = page.get_pixmap(dpi=RENDER_DPI, alpha=False)
        return page_pix

    blocks: list[dict] = []
    for block in data.get("blocks", []):
        if block.get("type") != 0:  # 0 = text, 1 = image
            continue
        kept_lines: list[str] = []
        sizes: list[float] = []
        for line in block.get("lines", []):
            parts = []
            for span in line.get("spans", []):
                span_text = sanitize_text(span.get("text", ""))
                reason = hidden_reason(span, page.rect, pixmap_getter)
                if reason:
                    hidden_log.append(
                        f"p{page_number} {reason}: {span_text[:60]!r}"
                    )
                    continue
                if span_text.strip():
                    parts.append(span_text)
                    sizes.append(float(span.get("size", 0.0)))
            if parts:
                kept_lines.append(" ".join(parts))
        text = " ".join(kept_lines)
        text = " ".join(text.split())  # normalize whitespace
        if not text:
            continue
        blocks.append(
            {
                "bbox": block["bbox"],
                "text": text,
                "max_size": max(sizes) if sizes else 0.0,
            }
        )

    ordered = order_blocks(blocks, page.rect.width)

    # Section headings: clearly larger than the page median font size.
    body_sizes = [b["max_size"] for b in ordered if b["max_size"]]
    median_size = statistics.median(body_sizes) if body_sizes else 0.0

    paragraphs: list[Paragraph] = []
    for idx, b in enumerate(ordered):
        is_heading = (
            median_size > 0
            and b["max_size"] >= median_size * 1.25
            and b["max_size"] >= 11.0
            and len(b["text"]) <= 120
        )
        paragraphs.append(
            Paragraph(
                page=page_number,
                index=idx + 1,
                text=b["text"],
                section=b["text"] if is_heading else None,
            )
        )
    return paragraphs


def build_chunks(paragraphs: list[Paragraph]) -> list[Chunk]:
    """Group consecutive paragraphs into logical chunks.

    Each chunk keeps the ordered list of its individual paragraphs so
    citations can later be resolved to an exact page and fragment.
    """
    chunks: list[Chunk] = []
    current: list[Paragraph] = []
    current_chars = 0
    current_section: str | None = None
    section_at_start: str | None = None

    def flush() -> None:
        nonlocal current, current_chars, section_at_start
        if not current:
            return
        chunks.append(
            Chunk(
                text="\n\n".join(p.text for p in current),
                paragraphs=[
                    {"page": p.page, "index": p.index, "text": p.text}
                    for p in current
                ],
                section=section_at_start,
                page_start=current[0].page,
                page_end=current[-1].page,
            )
        )
        current = []
        current_chars = 0
        section_at_start = None

    for p in paragraphs:
        if p.section:
            current_section = p.section
            # A heading always opens a new chunk: it must never end up as
            # the last paragraph of the previous chunk, or retrieval can
            # surface the heading without its body (sushi-go tie-break
            # regression).
            flush()
        cost = len(p.text) + 2
        pages = {q.page for q in current} | {p.page}
        if current and (
            current_chars + cost > MAX_CHUNK_CHARS or len(pages) > MAX_CHUNK_PAGES
        ):
            flush()
        if not current:
            section_at_start = current_section
        current.append(p)
        current_chars += cost
    flush()
    return chunks


def embedding_text(chunk: Chunk) -> str:
    """Text sent to the embedder: the active section heads the chunk.

    Chunks that start mid-section (forced by the size/page caps) would
    otherwise be embedded without any heading context, weakening their
    similarity to questions phrased with section words ("desempate",
    "final de partida"). The stored `text`/`paragraphs` stay untouched so
    citation resolution keeps matching the exact page fragments.
    """
    if chunk.section and not chunk.text.startswith(chunk.section):
        return f"{chunk.section}\n{chunk.text}"
    return chunk.text


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def embed_texts(texts: list[str]) -> list[list[float]]:
    """Embed in batches with the official OpenAI SDK (embeddings only)."""
    client = openai.OpenAI(api_key=config.OPENAI_API_KEY)
    vectors: list[list[float]] = []
    batch_size = 32
    for i in range(0, len(texts), batch_size):
        resp = client.embeddings.create(
            model=config.EMBEDDING_MODEL,
            input=texts[i : i + batch_size],
            dimensions=config.EMBEDDING_DIMENSIONS,
        )
        vectors.extend(item.embedding for item in resp.data)
    return vectors


def ingest_game(conn, entry: dict, force: bool = False) -> str:
    """Ingest one catalog entry. Returns a short outcome for logging.

    `force` re-ingests even when the PDF fingerprint is unchanged (used
    after fixing extraction/chunking code so stored chunks are rebuilt).
    """
    slug = entry["slug"]
    pdf_path = rulebook_path(entry["pdf_filename"])
    if not pdf_path.is_file():
        log.warning("[%s] PDF missing: %s", slug, pdf_path)
        return "missing-pdf"

    fingerprint = sha256_file(pdf_path)
    row = conn.execute(
        "SELECT pdf_sha256 FROM games WHERE id = %s", (slug,)
    ).fetchone()
    chunk_count = conn.execute(
        "SELECT count(*) FROM document_chunks WHERE game_id = %s", (slug,)
    ).fetchone()[0]
    if not force and row and row[0] == fingerprint and chunk_count > 0:
        log.info("[%s] up to date (%d chunks) — skipping", slug, chunk_count)
        return "skipped"

    hidden_log: list[str] = []
    paragraphs: list[Paragraph] = []
    with pymupdf.open(pdf_path) as doc:
        page_count = doc.page_count
        for number in range(page_count):
            paragraphs.extend(extract_page(doc[number], number + 1, hidden_log))

    if hidden_log:
        log.warning(
            "[%s] filtered %d hidden/suspicious spans, e.g. %s",
            slug,
            len(hidden_log),
            "; ".join(hidden_log[:5]),
        )
    if not paragraphs:
        log.warning("[%s] no extractable text — skipping", slug)
        return "empty"

    chunks = build_chunks(paragraphs)
    log.info(
        "[%s] %d pages → %d paragraphs → %d chunks; embedding…",
        slug,
        page_count,
        len(paragraphs),
        len(chunks),
    )
    vectors = embed_texts([embedding_text(c) for c in chunks])

    with conn.transaction():
        conn.execute(
            """
            INSERT INTO games (id, title, description, pdf_filename,
                               cover_filename, glossary, pdf_sha256,
                               page_count, ingested_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, now())
            ON CONFLICT (id) DO UPDATE SET
                title = EXCLUDED.title,
                description = EXCLUDED.description,
                pdf_filename = EXCLUDED.pdf_filename,
                cover_filename = EXCLUDED.cover_filename,
                glossary = EXCLUDED.glossary,
                pdf_sha256 = EXCLUDED.pdf_sha256,
                page_count = EXCLUDED.page_count,
                ingested_at = now()
            """,
            (
                slug,
                entry.get("title", slug),
                entry.get("description", ""),
                entry["pdf_filename"],
                entry.get("cover_filename"),
                json.dumps(entry.get("glossary")) if entry.get("glossary") else None,
                fingerprint,
                page_count,
            ),
        )
        # Re-ingesting a modified PDF replaces its chunks atomically.
        conn.execute("DELETE FROM document_chunks WHERE game_id = %s", (slug,))
        for idx, (chunk, vector) in enumerate(zip(chunks, vectors, strict=True)):
            conn.execute(
                """
                INSERT INTO document_chunks
                    (game_id, chunk_index, text, paragraphs, section,
                     page_start, page_end, embedding, embedding_model)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s::vector, %s)
                """,
                (
                    slug,
                    idx,
                    chunk.text,
                    json.dumps(chunk.paragraphs),
                    chunk.section,
                    chunk.page_start,
                    chunk.page_end,
                    json.dumps(vector),  # '[0.1,...]' is pgvector's input format
                    config.EMBEDDING_MODEL,
                ),
            )
    log.info("[%s] ingested %d chunks", slug, len(chunks))
    return "ingested"


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Ingest rulebook PDFs into PostgreSQL (idempotent)."
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="re-extract and re-embed every PDF even if its fingerprint is unchanged",
    )
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.INFO, format="%(levelname)s %(name)s: %(message)s"
    )
    if not config.OPENAI_API_KEY:
        sys.exit(
            "OPENAI_API_KEY is missing. Create backend/.env with at least:\n"
            "  OPENAI_API_KEY=<your-openai-key>\n"
            "  DATABASE_URL=postgresql://boardgame:boardgame@localhost:5432/boardgame"
        )
    if not config.CATALOG_PATH.is_file() and not config.CATALOG_LOCAL_PATH.is_file():
        sys.exit(
            f"Catalog not found: {config.CATALOG_PATH} "
            f"(or {config.CATALOG_LOCAL_PATH})"
        )

    ensure_schema()
    entries = load_entries()
    outcomes: dict[str, int] = {}
    with connect() as conn:
        for entry in entries:
            outcome = ingest_game(conn, entry, force=args.force)
            outcomes[outcome] = outcomes.get(outcome, 0) + 1
    log.info("done: %s", outcomes)


if __name__ == "__main__":
    main()
