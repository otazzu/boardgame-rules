"""Unit tests for frontend origin parsing (comma-separated FRONTEND_ORIGIN)."""

from app.config import parse_origins


def test_single_origin_kept_as_list():
    assert parse_origins("http://localhost:3000") == ["http://localhost:3000"]


def test_comma_separated_origins_are_split_and_trimmed():
    raw = "https://boardgame-rules.amplify.app, https://preview-mxsx--boardgame-rules.amplify.app"
    assert parse_origins(raw) == [
        "https://boardgame-rules.amplify.app",
        "https://preview-mxsx--boardgame-rules.amplify.app",
    ]


def test_trailing_slashes_blank_entries_and_duplicates_are_removed():
    raw = "https://boardgame-rules.amplify.app/ , , https://boardgame-rules.amplify.app"
    assert parse_origins(raw) == ["https://boardgame-rules.amplify.app"]
