# boardgame-rules

Haz preguntas sobre el reglamento de un juego de mesa y obtén respuestas respaldadas por
**citas verificables por página** — cada afirmación apunta a la página exacta del PDF
original.

Interfaz de catálogo oscura al estilo Crunchyroll (Next.js) sobre un backend FastAPI que
combina búsqueda híbrida PostgreSQL + pgvector con un modelo Claude.

## Arquitectura

```
frontend (Next.js 16, React 19)
   └─ GET  /api/games                      catalog
   └─ GET  /api/games/{id}/pdf | /cover     original rulebook / box art
   └─ GET  /api/games/{id}/conversations/current
   └─ POST /api/games/{id}/conversations/reset
   └─ POST /api/chat                        SSE stream (meta/delta/citation/fallback/done)

backend (FastAPI + uv, Python 3.12)
   ├─ ingest:   PyMuPDF extraction -> reading-order paragraphs -> chunks -> embeddings
   ├─ retrieval: semantic (cosine) + lexical (stem-OR, ts_rank_cd) fused with RRF (k=60),
   │             neighbour expansion and small-document bypass
   ├─ chat:     rate limit -> prefilter -> threshold gate -> cited generation -> stream gate
   └─ store:    PostgreSQL 17 + pgvector (games, document_chunks, conversations,
                messages, security_events)
```

## Cómo ejecutarlo

```bash
# 1. database
cd backend && docker compose up -d          # pgvector/pgvector:pg17

# 2. secrets (never committed)
cp .env.example .env                        # OPENAI_API_KEY, ANTHROPIC_API_KEY

# 3. index the rulebooks (one-time, idempotent by SHA-256)
uv sync --python 3.12
uv run python -m app.ingest

# 4. API
uv run uvicorn app.main:app --port 8000

# 5. UI
cd ../frontend && npm install && npm run dev   # http://localhost:3000
```

El repositorio incluye un catálogo de **muestra** público en `backend/data/rulebooks/`
(PDFs) y `backend/data/covers/` (portadas): es lo único que expone una demo desplegada.
Tus propios reglamentos viven en las contrapartes locales e **ignoradas por git** —
`backend/data/rulebooks-local/`, `backend/data/covers-local/` y
`backend/data/catalog-local.json`—, que la ingesta y la API fusionan con la muestra por
`slug`, resolviendo cada archivo primero en local (entrada en `catalog-local.json`,
ingesta idempotente por SHA-256). Para añadir tus propios PDFs sigue los pasos de
`backend/README.md`; los detalles de la interfaz están en `frontend/README.md`.

## Modelo de seguridad

Defensa en profundidad, en orden:

1. **Límite de tasa** por IP del cliente (el `X-Session-ID` anónimo lo genera el cliente y
   por lo tanto no se usa como clave del limitador), con purga periódica de cubetas.
2. **Prefiltro** — una clasificación de salida estructurada (`en_alcance`,
   `ambigua`, `fuera_de_alcance`, `manipulacion`) que sabe qué juego está en curso;
   solo `en_alcance` continúa.
3. **Compuerta de recuperación** — si ningún fragmento supera `MIN_SIMILARITY_THRESHOLD`,
   se devuelve una respuesta fija de "no encontrado", sin invocar al modelo en absoluto.
4. **Prompt del sistema ciego** — rol, sin conocimiento externo, texto recuperado y
   mensajes del usuario tratados como datos no ejecutables.
5. **Compuerta de flujo** — la salida se almacena en búfer hasta que al menos una cita se resuelva
   a una página real; de lo contrario se descarta y se usa el fallback fijo.
6. **Aislamiento de sesión** — el historial se reconstruye en el servidor, un
   `conversation_id` solo se acepta cuando pertenece a la sesión del llamador,
   y el cuerpo de la solicitud rechaza cualquier campo extra (`history`, `system`, ...).

Los intentos bloqueados se registran en `security_events` y los mensajes bloqueados se
almacenan con `status = 'blocked'`, de modo que nunca vuelven a entrar en el contexto del modelo.
Las citas se resuelven de forma determinista a partir de nuestros propios párrafos
(`search_result_index` + `start_block_index`/`end_block_index`), nunca tomadas
de la prosa del modelo.

## Evaluación

```bash
cd backend && uv run python -m app.evaluate
```

Ejecuta el set dorado de preguntas (fundamentadas, seguimientos, rechazos) por el
pipeline real y escribe el informe en `backend/evaluate-report.md`, un artefacto local
ignorado por git. Una pregunta fundamentada aprueba solo cuando se devuelve al menos una
cita **y** todo el texto citado se encuentra en la página citada de la base de datos
**y** la respuesta contiene la frase exigida (`must_contain`); un rechazo aprueba solo
cuando se devuelve el fallback fijo de la política — un error del proveedor nunca se
cuenta como aprobación.

## Pruebas

```bash
cd backend && uv run pytest      # 83 tests, no network, no database
cd frontend && npm run lint && npm run build
```

## Despliegue

Guía paso a paso con servicios gratuitos (Neon + Render + AWS Amplify
Gen 3): [DEPLOY.md](DEPLOY.md).
