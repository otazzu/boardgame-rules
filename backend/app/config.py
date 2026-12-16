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

load_dotenv(BACKEND_DIR / ".env")

DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql://boardgame:boardgame@localhost:5432/boardgame"
)
FRONTEND_ORIGIN = os.environ.get("FRONTEND_ORIGIN", "http://localhost:3000")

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

# --- Security ---
MESSAGE_MAX_LENGTH = int(os.environ.get("MESSAGE_MAX_LENGTH", "500"))
