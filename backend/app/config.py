"""Runtime configuration.

Every value comes from the environment (backend/.env via python-dotenv),
so no secret is ever hardcoded or committed.
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BACKEND_DIR / "data"
RULEBOOKS_DIR = DATA_DIR / "rulebooks"
COVERS_DIR = DATA_DIR / "covers"
CATALOG_PATH = RULEBOOKS_DIR / "catalog.json"
# Git-ignored local counterparts: users drop their own PDFs, covers and
# catalog entries here without touching the repo (see app/catalog.py).
RULEBOOKS_LOCAL_DIR = DATA_DIR / "rulebooks-local"
COVERS_LOCAL_DIR = DATA_DIR / "covers-local"
CATALOG_LOCAL_PATH = DATA_DIR / "catalog-local.json"

load_dotenv(BACKEND_DIR / ".env")

DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql://boardgame:boardgame@localhost:5432/boardgame"
)


def parse_origins(raw: str) -> list[str]:
    """Parse a comma-separated FRONTEND_ORIGIN list into clean CORS origins.

    Browsers send the Origin header without a trailing slash and without
    duplicates, so trim whitespace, strip trailing slashes, drop blanks and
    dedupe while keeping the declaration order.
    """
    origins: list[str] = []
    for item in raw.split(","):
        origin = item.strip().rstrip("/")
        if origin and origin not in origins:
            origins.append(origin)
    return origins


FRONTEND_ORIGINS = parse_origins(
    os.environ.get("FRONTEND_ORIGIN", "http://localhost:3000")
)

# --- LLM / embeddings ---
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")
CLAUDE_MODEL = os.environ.get("CLAUDE_MODEL", "claude-haiku-5-5")
EMBEDDING_MODEL = os.environ.get("EMBEDDING_MODEL", "text-embedding-3-large")
EMBEDDING_DIMENSIONS = int(os.environ.get("EMBEDDING_DIMENSIONS", "1536"))

# --- Retrieval ---
# Minimum cosine similarity of the best retrieved chunk before the LLM
# is allowed to answer; below it the fixed "not found" reply is used.
MIN_SIMILARITY_THRESHOLD = float(os.environ.get("MIN_SIMILARITY_THRESHOLD", "0.30"))
RRF_K = int(os.environ.get("RRF_K", "60"))
RETRIEVAL_LIMIT = int(os.environ.get("RETRIEVAL_LIMIT", "8"))
# Neighbour expansion: for every fused hit, also fetch chunk_index±radius
# (same game) so a retrieved heading always arrives with its body. 0
# disables the expansion.
NEIGHBOR_RADIUS = int(os.environ.get("NEIGHBOR_RADIUS", "1"))
# Small-document bypass: when a rulebook has at most this many chunks,
# send ALL of them to the LLM in document order instead of ranking —
# short rulebooks fit the context easily and ranking can only lose
# answers. 0 disables the bypass.
SMALL_DOC_MAX_CHUNKS = int(os.environ.get("SMALL_DOC_MAX_CHUNKS", "16"))

# --- Generation ---
ANSWER_MAX_TOKENS = int(os.environ.get("ANSWER_MAX_TOKENS", "2048"))
HISTORY_MESSAGES = int(os.environ.get("HISTORY_MESSAGES", "6"))

# --- Security ---
MESSAGE_MAX_LENGTH = int(os.environ.get("MESSAGE_MAX_LENGTH", "500"))
RATE_LIMIT_WINDOW_SECONDS = int(os.environ.get("RATE_LIMIT_WINDOW_SECONDS", "60"))
RATE_LIMIT_MAX_MESSAGES = int(os.environ.get("RATE_LIMIT_MAX_MESSAGES", "20"))
