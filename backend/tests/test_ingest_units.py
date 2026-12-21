"""Unit tests for the pure extraction/chunking helpers of app.ingest."""

from types import SimpleNamespace

from app.ingest import (
    Paragraph,
    build_chunks,
    embedding_text,
    hidden_reason,
    order_blocks,
    sanitize_text,
)

# A6-ish page: 600 x 800 pt
RECT = SimpleNamespace(x0=0.0, y0=0.0, x1=600.0, y1=800.0)


def span(size=10.0, color=0, bbox=(10.0, 10.0, 100.0, 20.0), text="x"):
    return {"size": size, "color": color, "bbox": bbox, "text": text}


# --- hidden text filtering ---


def test_tiny_font_is_filtered():
    assert hidden_reason(span(size=3.0), RECT) == "tiny_font"


def test_background_coloured_text_is_filtered():
    assert hidden_reason(span(color=0xFFFFFF), RECT) == "background_color"


def test_out_of_bounds_text_is_filtered():
    assert hidden_reason(span(bbox=(610.0, 10.0, 700.0, 20.0)), RECT) == "out_of_bounds"
    assert hidden_reason(span(bbox=(-50.0, -50.0, -5.0, -5.0)), RECT) == "out_of_bounds"


def test_normal_text_is_kept():
    assert hidden_reason(span(), RECT) is None


# --- control-character sanitising ---

def test_nul_bytes_are_stripped():
    # stella.pdf encodes bullet glyphs as U+0000; PostgreSQL text/jsonb
    # columns reject them, so extraction must remove them first.
    assert sanitize_text("\x00 1 Tablero") == " 1 Tablero"
    assert sanitize_text("a\x00b") == "ab"


def test_other_control_characters_are_stripped():
    assert sanitize_text("a\x07b\x1fc\x7f") == "abc"


def test_tabs_and_newlines_survive_sanitising():
    assert sanitize_text("a\tb\nc") == "a\tb\nc"


# --- visible vs invisible coloured text (rendered page) ---

def test_white_on_white_is_hidden_but_white_on_dark_is_visible():
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page(width=200, height=120)
    # White glyphs on the default white page: truly invisible.
    page.insert_text((10, 30), "INVISIBLE", fontsize=12, color=(1, 1, 1))
    # White glyphs on a dark panel: legitimate design, must be kept.
    page.draw_rect(pymupdf.Rect(0, 50, 200, 120), color=None, fill=(0, 0, 0))
    page.insert_text((10, 90), "VISIBLE", fontsize=12, color=(1, 1, 1))

    pix = page.get_pixmap(dpi=72, alpha=False)
    spans = {
        s["text"]: s
        for b in page.get_text("dict")["blocks"]
        for line in b.get("lines", [])
        for s in line.get("spans", [])
    }
    assert (
        hidden_reason(spans["INVISIBLE"], page.rect, lambda: pix)
        == "background_color"
    )
    assert hidden_reason(spans["VISIBLE"], page.rect, lambda: pix) is None


# --- column ordering ---


def block(bbox, text):
    return {"bbox": bbox, "text": text, "max_size": 10.0}


def test_single_column_sorted_by_y():
    blocks = [block((10, 30, 590, 50), "c"), block((10, 10, 590, 25), "a"), block((10, 20, 590, 28), "b")]
    ordered = order_blocks(blocks, page_width=600)
    assert [b["text"] for b in ordered] == ["a", "b", "c"]


def test_two_columns_read_left_then_right():
    blocks = [
        block((400, 40, 590, 60), "R1"),
        block((10, 50, 200, 70), "L1"),
        block((400, 5, 590, 25), "R0"),
        block((10, 10, 200, 30), "L0"),
    ]
    ordered = order_blocks(blocks, page_width=600)
    assert [b["text"] for b in ordered] == ["L0", "L1", "R0", "R1"]


def test_spanning_block_goes_first_in_two_column_page():
    blocks = [
        block((50, 0, 550, 8), "H"),
        block((10, 50, 200, 70), "L1"),
        block((10, 10, 200, 30), "L0"),
        block((400, 5, 590, 25), "R0"),
        block((400, 40, 590, 60), "R1"),
    ]
    ordered = order_blocks(blocks, page_width=600)
    assert ordered[0]["text"] == "H"


# --- chunking ---


def para(page=1, index=1, text="t", section=None):
    return Paragraph(page=page, index=index, text=text, section=section)


def test_short_paragraphs_group_into_one_chunk():
    chunks = build_chunks([para(text="a"), para(index=2, text="b")])
    assert len(chunks) == 1
    assert chunks[0].text == "a\n\nb"
    assert chunks[0].paragraphs == [
        {"page": 1, "index": 1, "text": "a"},
        {"page": 1, "index": 2, "text": "b"},
    ]
    assert chunks[0].page_start == 1 and chunks[0].page_end == 1


def test_chunk_splits_on_max_chars():
    big = "x" * 700
    chunks = build_chunks([para(text=big), para(index=2, text=big)])
    assert len(chunks) == 2


def test_chunk_never_spans_more_than_two_pages():
    paras = [para(page=p, index=1, text="short") for p in (1, 2, 3)]
    chunks = build_chunks(paras)
    assert len(chunks) == 2
    assert chunks[0].page_start == 1 and chunks[0].page_end == 2
    assert chunks[1].page_start == 3


def test_section_propagates_to_following_chunks():
    paras = [
        para(index=1, text="Setup", section="Setup"),
        para(index=2, text="rules text"),
        para(page=2, index=1, text="more text"),
        para(page=3, index=1, text="next"),
    ]
    chunks = build_chunks(paras)
    assert chunks[0].section == "Setup"
    # Page-span cap forces a second chunk; section persists.
    assert chunks[1].section == "Setup"


def test_heading_flushes_and_opens_its_own_chunk():
    # Regression (sushi-go tie-break failure): the heading used to be the
    # LAST paragraph of the previous chunk, so the LLM saw "06. Final de
    # partida y desempate" with no body text after it.
    paras = [
        para(index=1, text="body of section one"),
        para(index=2, text="02. Next section", section="02. Next section"),
        para(index=3, text="body of section two"),
    ]
    chunks = build_chunks(paras)
    assert len(chunks) == 2
    assert chunks[0].text == "body of section one"
    assert chunks[1].text == "02. Next section\n\nbody of section two"
    assert chunks[1].section == "02. Next section"


def test_trailing_heading_with_no_body_stays_its_own_chunk():
    paras = [
        para(index=1, text="body"),
        para(index=2, text="09. Appendix", section="09. Appendix"),
    ]
    chunks = build_chunks(paras)
    assert len(chunks) == 2
    assert chunks[1].text == "09. Appendix"


# --- embedding text (section-prefixed) ---


def test_embedding_text_prefixes_active_section():
    chunks = build_chunks(
        [
            para(index=1, text="Setup", section="Setup"),
            para(index=2, text="rules text"),
            para(page=2, index=1, text="more text"),
            para(page=3, index=1, text="continuation on next page"),
        ]
    )
    # The page-span cap (3 distinct pages) forces a second chunk that does
    # not start with its heading, so the embedder text must carry the
    # section for context.
    assert len(chunks) == 2
    assert chunks[1].text == "continuation on next page"
    assert chunks[1].section == "Setup"
    assert embedding_text(chunks[1]) == "Setup\ncontinuation on next page"


def test_embedding_text_does_not_duplicate_the_heading():
    chunks = build_chunks(
        [para(index=1, text="Setup", section="Setup"), para(index=2, text="body")]
    )
    assert embedding_text(chunks[0]) == chunks[0].text


def test_embedding_text_without_section_is_unchanged():
    chunks = build_chunks([para(index=1, text="plain body")])
    assert embedding_text(chunks[0]) == "plain body"
