"""Unit tests for app.catalog: sample + local merge and file resolution."""

import json
from types import SimpleNamespace

import pytest

from app import catalog, config


def entry(slug, **extra):
    return {"slug": slug, "title": slug.title(), "pdf_filename": f"{slug}.pdf", **extra}


def write_json(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")


@pytest.fixture
def tree(tmp_path, monkeypatch):
    """Point every catalog path at an isolated tmp tree."""
    paths = SimpleNamespace(
        rulebooks=tmp_path / "rulebooks",
        covers=tmp_path / "covers",
        rulebooks_local=tmp_path / "rulebooks-local",
        covers_local=tmp_path / "covers-local",
        catalog=tmp_path / "rulebooks" / "catalog.json",
        catalog_local=tmp_path / "catalog-local.json",
    )
    for d in (paths.rulebooks, paths.covers, paths.rulebooks_local, paths.covers_local):
        d.mkdir()
    monkeypatch.setattr(config, "CATALOG_PATH", paths.catalog)
    monkeypatch.setattr(config, "CATALOG_LOCAL_PATH", paths.catalog_local)
    monkeypatch.setattr(config, "RULEBOOKS_DIR", paths.rulebooks)
    monkeypatch.setattr(config, "COVERS_DIR", paths.covers)
    monkeypatch.setattr(config, "RULEBOOKS_LOCAL_DIR", paths.rulebooks_local)
    monkeypatch.setattr(config, "COVERS_LOCAL_DIR", paths.covers_local)
    return paths


# --- catalog merge ---


def test_sample_only_when_no_local_catalog(tree):
    write_json(tree.catalog, [entry("catan"), entry("bang")])
    assert [e["slug"] for e in catalog.load_entries()] == ["catan", "bang"]


def test_local_entries_are_appended(tree):
    write_json(tree.catalog, [entry("catan")])
    write_json(tree.catalog_local, [entry("mi-juego")])
    assert [e["slug"] for e in catalog.load_entries()] == ["catan", "mi-juego"]


def test_local_entry_overrides_sample_slug(tree):
    write_json(tree.catalog, [entry("catan", description="sample")])
    write_json(tree.catalog_local, [entry("catan", description="local")])
    entries = catalog.load_entries()
    assert len(entries) == 1
    assert entries[0]["description"] == "local"


def test_invalid_local_catalog_is_ignored(tree):
    write_json(tree.catalog, [entry("catan")])
    tree.catalog_local.write_text("{not json", encoding="utf-8")
    assert [e["slug"] for e in catalog.load_entries()] == ["catan"]


def test_local_catalog_that_is_not_a_list_is_ignored(tree):
    write_json(tree.catalog, [entry("catan")])
    write_json(tree.catalog_local, {"slug": "mi-juego"})
    assert [e["slug"] for e in catalog.load_entries()] == ["catan"]


def test_entries_without_slug_are_skipped(tree):
    write_json(tree.catalog, [entry("catan"), {"title": "no slug"}, "junk"])
    assert [e["slug"] for e in catalog.load_entries()] == ["catan"]


def test_missing_sample_catalog_uses_local_only(tree):
    write_json(tree.catalog_local, [entry("mi-juego")])
    assert [e["slug"] for e in catalog.load_entries()] == ["mi-juego"]


def test_no_catalogs_at_all_yields_empty_list(tree):
    assert catalog.load_entries() == []


# --- file resolution ---


def test_rulebook_prefers_local_copy(tree):
    (tree.rulebooks / "catan.pdf").write_bytes(b"sample")
    (tree.rulebooks_local / "catan.pdf").write_bytes(b"local")
    assert catalog.rulebook_path("catan.pdf") == tree.rulebooks_local / "catan.pdf"


def test_rulebook_falls_back_to_sample(tree):
    (tree.rulebooks / "catan.pdf").write_bytes(b"sample")
    assert catalog.rulebook_path("catan.pdf") == tree.rulebooks / "catan.pdf"


def test_rulebook_missing_everywhere_returns_sample_path(tree):
    # Callers check is_file() on the result; the sample path is the
    # canonical "not found" location for error messages.
    assert catalog.rulebook_path("nope.pdf") == tree.rulebooks / "nope.pdf"


def test_cover_prefers_local_copy(tree):
    (tree.covers / "catan.jpg").write_bytes(b"sample")
    (tree.covers_local / "catan.jpg").write_bytes(b"local")
    assert catalog.cover_path("catan.jpg") == tree.covers_local / "catan.jpg"


def test_cover_falls_back_to_sample(tree):
    (tree.covers / "catan.jpg").write_bytes(b"sample")
    assert catalog.cover_path("catan.jpg") == tree.covers / "catan.jpg"


def test_cover_missing_everywhere_returns_sample_path(tree):
    assert catalog.cover_path("nope.jpg") == tree.covers / "nope.jpg"
