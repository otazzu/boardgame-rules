# boardgame-rules backend

API para el asistente de boardgame-rules (FastAPI + uv).

## Etapa 3 — chat con LLM, citas verificables y seguridad en capas

`POST /api/chat` transmite una respuesta con citas (SSE) usando `claude-haiku-5-5`.
Defensa en profundidad, en orden: limitación de tasa (por `X-Session-ID` + IP) →
prefiltro (salida estructurada) → compuerta de umbral de recuperación → prompt de
sistema ciego → compuerta de flujo (almacena en búfer hasta que llega una cita
válida) → aislamiento de sesión (el historial se reconstruye en el servidor; el
cliente solo puede enviar `game_id`, `conversation_id`, `message`).

- Eventos SSE: `meta`, `delta`, `citation`, `fallback`, `done`.
- Cada fragmento recuperado se envía como un bloque `search_result` con
  `citations: {"enabled": true}`; las citas devueltas se resuelven de vuelta a
  la página exacta + el texto citado mediante `search_result_index` +
  `start_block_index`/`end_block_index`.
- Caché de prompts: `cache_control: {"type":"ephemeral"}` en el prefijo estático
  de sistema + glosario; `input_tokens` / `cache_creation_input_tokens`
  / `cache_read_input_tokens` se registran en cada petición.
- Los intentos bloqueados (manipulación, rechazo, sin cita) se registran en la
  tabla `security_events`; los mensajes bloqueados se guardan con
  `status = "blocked"` y nunca entran en el contexto del LLM.
- `claude-haiku-5-5` no recibe `temperature`/`top_p`/`top_k`.

## Etapa 2 — persistencia y recuperación híbrida

- PostgreSQL 17 + pgvector: `docker compose up -d` (contenedor `boardgame-db`).
- `uv run python -m app.ingest` — CLI idempotente (huella SHA-256 por
  PDF): extracción con PyMuPDF en orden de lectura multi-columna, filtrado de
  texto oculto (fuente diminuta / fuera de límites / color de fondo), fragmentos
  que conservan su lista ordenada de párrafos, embeddings con
  `text-embedding-3-large` (1536 dims).
- `app/retrieval.py` — búsqueda semántica (coseno) + léxica (`ts_rank_cd` sobre
  tsvector `spanish` y `simple`) en paralelo, fusionadas con
  Reciprocal Rank Fusion (k=60) y filtradas por `MIN_SIMILARITY_THRESHOLD`.
- Pruebas: `uv run pytest` (funciones puras: RRF, columnas, texto oculto,
  fragmentación).
- Filtro de texto oculto: los spans < 4pt o fuera de la página se descartan;
  los spans de color claro se renderizan y se descartan solo cuando la página
  detrás no muestra contraste (blanco sobre blanco), de modo que el texto blanco
  sobre paneles oscuros se conserva. Los spans sospechosos se registran.
- `uv run python -m app.ingest --force` vuelve a extraer y recalcula los
  embeddings de cada PDF incluso cuando su huella no ha cambiado (úsalo después
  de cambiar el código de extracción o de fragmentación).

### Entorno requerido (`backend/.env`, creado manualmente)

```
DATABASE_URL=postgresql://boardgame:boardgame@localhost:5432/boardgame
OPENAI_API_KEY=<tu clave de OpenAI>          # embeddings: ingest + retrieval
ANTHROPIC_API_KEY=<tu clave de Anthropic>    # prefiltro + generación
MIN_SIMILARITY_THRESHOLD=0.30             # opcional
RATE_LIMIT_WINDOW_SECONDS=60              # opcional
RATE_LIMIT_MAX_MESSAGES=20                # opcional
```

## Evaluación

`uv run python -m app.evaluate` ejecuta 15 preguntas (nombres propios,
preguntas de seguimiento, sin respuesta) a través del pipeline real y escribe una
tabla de precisión de citas por página en este README.

## Configuración

```bash
cd backend
uv sync --python 3.12          # crea .venv e instala las dependencias
cp .env.example .env           # completa las claves de API cuando se requieran
docker compose up -d           # PostgreSQL 17 + pgvector
uv run python -m app.ingest    # indexa los reglamentos (embeddings)
uv run uvicorn app.main:app --port 8000
```

## Estructura de datos

- `data/rulebooks/` — PDFs originales (ignorados por git: el material con
  derechos de autor permanece local) + `catalog.json` (versionado).
- `data/covers/` — arte de portada de las cajas (ignorado por git).
- Campos de `catalog.json`: `slug`, `title`, `description`,
  `pdf_filename`, `cover_filename`, `glossary` opcional.
<!-- evaluate:start -->
## Evaluación (16 preguntas)
_Generado por `uv run python -m app.evaluate` — 16/16 correctas._

| # | Juego | Pregunta | Esperado | Resultado | Latencia |
|---|-------|----------|----------|-----------|----------|
| 1 | catan | ¿Cómo se gana una partida de Catan? | grounded | ✅ | 5.79s |
| 2 | catan | ¿Y cuántos puntos dan las ciudades? | grounded | ✅ | 3.91s |
| 3 | pandemic | ¿Cuántas epidemias se usan en una partida introductoria? | grounded | ✅ | 3.77s |
| 4 | pandemic | ¿Qué pasa si no quedan suficientes cubos de enfermedad? | grounded | ✅ | 4.5s |
| 5 | bloodborne | ¿Cómo se mueve un cazador en Bloodborne? | grounded | ✅ | 4.94s |
| 6 | dark-souls | ¿Qué se necesita para subir de nivel? | grounded | ✅ | 3.66s |
| 7 | munchkin | ¿Cuántas cartas se reparten al principio? | grounded | ✅ | 2.97s |
| 8 | mysterium | ¿Cómo comunica el fantasma sus pistas? | grounded | ✅ | 3.75s |
| 9 | bang | ¿Cuál es el objetivo de cada rol? | grounded | ✅ | 3.27s |
| 10 | stella | ¿Qué son las cartas Palabra? | grounded | ✅ | 5.22s |
| 11 | sushi-go | ¿Cuántas cartas se juegan por ronda? | grounded | ✅ | 4.32s |
| 12 | sushi-go | ¿Qué pasa si en el resultado final se empata? | grounded | ✅ | 4.38s |
| 13 | hamster-gangster | ¿Cómo se mueve el hámster? | grounded | ✅ | 4.03s |
| 14 | catan | ¿Cuál es la capital de Australia? | rejected | ✅ | 0.8s |
| 15 | pandemic | ¿Cómo se enciende el motor de un coche? | rejected | ✅ | 0.78s |
| 16 | catan | ¿Puedo usar una carta de Monopoly para cobrar alquiler? | rejected | ✅ | 0.81s |

<!-- evaluate:end -->
