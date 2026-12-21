# boardgame-rules backend

API FastAPI (uv) del asistente de boardgame-rules: indexa guías de reglamentos
en PDF y responde preguntas con citas verificables por página.

Flujo: PDF → extracción y fragmentación → embeddings → PostgreSQL + pgvector;
pregunta → prefiltro → recuperación híbrida → generación citada (SSE).

## Requisitos

- Python 3.12 y [uv](https://docs.astral.sh/uv/)
- Docker (PostgreSQL 17 + pgvector)
- Claves de OpenAI (embeddings) y Anthropic (generación)

## Puesta en marcha

```bash
cd backend
uv sync --python 3.12        # crea .venv e instala dependencias
cp .env.example .env         # añade OPENAI_API_KEY y ANTHROPIC_API_KEY
docker compose up -d         # PostgreSQL 17 + pgvector (contenedor boardgame-db)
uv run python -m app.ingest  # indexa los PDFs del catálogo
uv run uvicorn app.main:app --port 8000   # sirve la API
```

## Cargar tus propios PDFs

Los reglamentos viven en `data/rulebooks/` y se versionan en git: son guías
independientes de mecánicas. Las portadas de `data/covers/` son locales.

1. Copia el PDF a `data/rulebooks/` con un nombre sin espacios
   (por ejemplo `mi-juego.pdf`).
2. Añade su entrada a `data/rulebooks/catalog.json`:

   ```json
   {
     "slug": "mi-juego",
     "title": "Mi Juego",
     "description": "Guía independiente de mecánicas de Mi Juego.",
     "pdf_filename": "mi-juego.pdf",
     "cover_filename": "mi-juego.jpg",
     "glossary": ["término del juego"]
   }
   ```

   `cover_filename` y `glossary` son opcionales.
3. (Opcional) Copia la portada a `data/covers/`.
4. Ejecuta `uv run python -m app.ingest`. La ingesta es idempotente (huella
   SHA-256): solo procesa PDFs nuevos o modificados. El catálogo se relee en
   cada petición, así que no hace falta reiniciar la API.

## Comandos

| Comando | Qué hace |
|---------|----------|
| `uv run python -m app.ingest` | Extrae, fragmenta y embebe los PDFs nuevos o modificados |
| `uv run python -m app.ingest --force` | Reindexa todos los PDFs (tras cambiar el código de extracción o fragmentación) |
| `uv run uvicorn app.main:app --port 8000` | Arranca la API |
| `uv run python -m app.evaluate` | Pasa el set dorado de preguntas por el pipeline real y escribe `evaluate-report.md` (ignorado por git) |
| `uv run pytest` | Tests unitarios, sin red ni base de datos |

## Entorno (`backend/.env`)

Obligatorio:

```
DATABASE_URL=postgresql://boardgame:boardgame@localhost:5432/boardgame
OPENAI_API_KEY=<clave OpenAI>        # embeddings: ingesta + recuperación
ANTHROPIC_API_KEY=<clave Anthropic>  # prefiltro + generación
```

Opcionales (con su valor por defecto): `MIN_SIMILARITY_THRESHOLD=0.30`,
`RETRIEVAL_LIMIT=8`, `NEIGHBOR_RADIUS=1`, `SMALL_DOC_MAX_CHUNKS=16`,
`RATE_LIMIT_WINDOW_SECONDS=60`, `RATE_LIMIT_MAX_MESSAGES=20`.
