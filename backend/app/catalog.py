"""Catalog loading with git-ignored local overrides.

The repository ships a public sample catalog (data/rulebooks/catalog.json)
plus its PDFs and covers. Users add their own rulebooks without touching
the repo through the local, git-ignored counterparts:

- data/catalog-local.json  — extra entries; same slug replaces the sample one
- data/rulebooks-local/    — local PDFs
- data/covers-local/       — local cover art

File resolution prefers the local directory and falls back to the sample
one, so a local entry may point at either location. In a production deploy
the local paths simply do not exist and only the sample catalog is served.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from app import config

log = logging.getLogger("app.catalog")


def _read_json_list(path: Path) -> list[dict]:
    """Read a catalog file; a missing or invalid file yields no entries."""
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        log.warning("invalid catalog %s: %s — ignored", path, exc)
        return []
    if not isinstance(raw, list):
        log.warning("catalog %s is not a JSON list — ignored", path)
        return []
    entries: list[dict] = []
    for item in raw:
        if isinstance(item, dict) and item.get("slug"):
            entries.append(item)
        else:
            log.warning("skipping catalog entry without slug in %s: %r", path, item)
    return entries


def load_entries() -> list[dict]:
    """Sample catalog merged with the local one; local wins per slug."""
    merged: dict[str, dict] = {}
    for entry in _read_json_list(config.CATALOG_PATH):
        merged[entry["slug"]] = entry
    for entry in _read_json_list(config.CATALOG_LOCAL_PATH):
        merged[entry["slug"]] = entry
    return list(merged.values())


def rulebook_path(filename: str) -> Path:
    """Local rulebook first, sample rulebook as fallback."""
    local = config.RULEBOOKS_LOCAL_DIR / filename
    return local if local.is_file() else config.RULEBOOKS_DIR / filename


def cover_path(filename: str) -> Path:
    """Local cover first, sample cover as fallback."""
    local = config.COVERS_LOCAL_DIR / filename
    return local if local.is_file() else config.COVERS_DIR / filename
