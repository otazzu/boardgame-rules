"""Unit tests for the pure extraction/chunking helpers of app.ingest."""

from types import SimpleNamespace

from app.ingest import Paragraph, build_chunks, hidden_reason, order_blocks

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
