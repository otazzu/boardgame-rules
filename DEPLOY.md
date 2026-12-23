# Despliegue gratuito (Neon + Render + AWS Amplify Gen 3)

Guía paso a paso para publicar la demo con coste $0 (sin Oracle Cloud):

| Pieza | Servicio | Plan |
|-------|----------|------|
| Base de datos PostgreSQL 17 + pgvector | [Neon](https://neon.com) | Free |
| Backend FastAPI (`backend/`) | [Render](https://render.com) | Free web service |
| Frontend Next.js 16 (`frontend/`) | [AWS Amplify Gen 3](https://docs.aws.amazon.com/amplify/latest/userguide/getting-started-next.html) | Basic ($0) |

Los únicos costes externos son las claves de OpenAI y Anthropic.

## Archivos de configuración del repo

| Archivo | Para qué sirve |
|---------|----------------|
| `render.yaml` | Blueprint de Render: web service Python con `rootDir: backend`, build con `uv sync --locked` + ingesta idempotente, arranque con `uvicorn` en `$PORT` y health check en `/health`. |
| `backend/.python-version` | Fija Python 3.12 en Render y uv. |
| `frontend/amplify.jsonc` | Configuración de Amplify Gen 3: instala con `npm ci` y construye con el adaptador de Next.js (`npx @aws-amplifygen3/adapter-nextjs`). |
| `.amplifyignore` | Evita que `aws amplifygen3 deploy --filter frontend` suba `backend/`, `.env*` locales, `.next/` o `node_modules/`. |

---

## Paso 1 — Base de datos en Neon

1. Crea una cuenta en <https://neon.com> y un **proyecto** nuevo.
   - Región: la misma que vayas a usar en Render (p. ej. AWS `us-east-2` si Render está en Ohio).
   - El rol y la base por defecto (`neondatabase` / `neondb`) sirven tal cual.
2. Copia la **connection string** que muestra el panel (botón *Connect*):
   ```
   postgresql://<usuario>:<password>@<host>.neon.tech/<db>?sslmode=require
   ```
   Ese valor será `DATABASE_URL` en Render.
3. Opcional (comprobación): en el *SQL Editor* de Neon ejecuta
   ```sql
   CREATE EXTENSION IF NOT EXISTS vector;
   ```
   La propia ingesta ya lo hace, pero así verificas permisos.

> Neon Free: 1 GB de storage por proyecto, 100 CU-horas/mes, 5 GB de egress,
> sin tarjeta. La computación escala a cero tras 5 min de inactividad (la
> primera consulta tarda ~0,5 s) y **no se pausa ni caduca** por inactividad.

## Paso 2 — Backend en Render

1. Sube la rama con `render.yaml` a GitHub:
   ```bash
   git push -u origin deploy
   ```
2. En <https://dashboard.render.com> → **New** → **Blueprint**, conecta tu
   cuenta de GitHub y elige el repo `otazzu/boardgame-rules` y la rama
   (`deploy` para probar; `main` si ya la fusionaste).
3. Render lee `render.yaml` y pide los valores de las variables `sync: false`:
   - `DATABASE_URL`: la connection string de Neon (Paso 1).
   - `OPENAI_API_KEY`: la clave de embeddings/ingesta.
   - `ANTHROPIC_API_KEY`: la clave del modelo.
   - `FRONTEND_ORIGIN`: déjalo con un valor provisional
     (`https://placeholder.example`) y se corrige en el Paso 4.
4. Pulsa **Apply / Create**. El build ejecuta:
   ```
   uv sync --locked && uv run python -m app.ingest
   ```
   La primera vez embebe los 10 PDFs de muestra (unos minutos y unos céntimos
   de OpenAI). Los deploys siguientes detectan las huellas SHA-256 y no
   vuelven a embeber nada. La ingesta va en el build porque el *pre-deploy
   command* de Render es solo para planes pagados.
5. Cuando el deploy quede **Live**, prueba:
   ```bash
   curl https://<tu-servicio>.onrender.com/health      # {"status":"ok"}
   curl https://<tu-servicio>.onrender.com/api/games   # catálogo
   ```
   La URL real (`https://<nombre>.onrender.com`) aparece en la parte
   superior del servicio en el dashboard. Si el nombre `boardgame-rules-api`
   estaba ocupado, Render añade un sufijo: usa la URL que muestre el panel.

> Render Free: 512 MB de RAM, 0,1 CPU, 750 horas-instancia/mes, 5 GB de
> bandwidth. El servicio se apaga tras 15 min sin tráfico y despierta en
> ~1 min con la primera petición. El filesystem es efímero: no importa,
> porque el catálogo de muestra viaja en el repo.

## Paso 3 — Frontend en AWS Amplify Gen 3

Amplify Hosting clásico solo soporta Next.js 12–15; este proyecto usa
Next.js 16.5.1, así que se despliega con el nuevo **Amplify Gen 3** (`aws
amplifygen3`), que soporta Next 15.5.15+ y 16.2+.

Requisitos locales:

- **AWS CLI v2** actualizado (incluye el subcomando `aws amplifygen3`;
  comprueba con `aws amplifygen3 help`).
- Credenciales de AWS: `aws login` (o `aws sso login` / `aws configure`).
- Recomendado por AWS: Node.js 24+ (el build corre en la nube con Node 24).

Pasos:

1. Desde la raíz del repo, haz el primer deploy (crea la app y la
   infraestructura en tu cuenta de AWS):
   ```bash
   aws amplifygen3 deploy --filter frontend
   ```
   `--filter frontend` indica que el monorepo se construye desde
   `frontend/` (sube los archivos desde la raíz del repo) y encuentra
   `frontend/amplify.jsonc` automáticamente. El build `npm ci` dispara el
   `postinstall` que copia los assets WASM de PDF.js a `public/pdfjs/`.
   Al terminar imprime la URL de preview
   (`https://preview-XXXX--boardgame-rules.amplify.app`).
2. Configura la URL del backend en el entorno de Amplify (se aplica en el
   siguiente deploy):
   ```bash
   aws amplifygen3 var set NEXT_PUBLIC_API_URL https://<tu-servicio>.onrender.com \
     --app boardgame-rules --env preview --env production
   ```
   `NEXT_PUBLIC_API_URL` se inyecta en el bundle del navegador durante el
   build, por eso hay que fijarla antes del deploy definitivo.
3. Publica en producción:
   ```bash
   aws amplifygen3 deploy --filter frontend --env production
   ```
   La salida muestra la URL de producción (`https://boardgame-rules.amplify.app`
   o con sufijo aleatorio si el nombre ya existía). **Anota esa URL.**

> Amplify Basic: $0/mes con 5 vCPU-horas de build/SSR/mes, 100 GB de
> transferencia, 1M de peticiones CDN; al superar un límite la app se pausa
> en vez de cobrar.

## Paso 4 — Cerrar el CORS (backend ↔ frontend)

El backend acepta los orígenes declarados en `FRONTEND_ORIGIN`
(separados por comas, sin barra final):

1. En Render → tu servicio → **Environment**, edita `FRONTEND_ORIGIN` con
   los orígenes que quieras permitir, por ejemplo producción y la URL de
   preview de Amplify en una sola variable:
   ```
   https://boardgame-rules.amplify.app,https://preview-mxsx--boardgame-rules.amplify.app
   ```
   El backend recorta espacios y barras finales y descarta duplicados.
   Guarda: Render redepliega solo (la ingesta del build se salta todo).
2. Verifica abriendo la URL del frontend → catálogo visible → abre un juego
   → pregunta al chat.

Si solo necesitas un origen (producción), `FRONTEND_ORIGIN` con un único
valor sigue funcionando igual que antes.

## Paso 5 (opcional) — Deploys automáticos desde GitHub

Para que un push dispare el despliegue del frontend:

```bash
aws amplifygen3 app edit --app boardgame-rules \
  --git https://github.com/otazzu/boardgame-rules --git-branch main
```

- `production` sigue la rama `main`.
- `preview` construye el resto de ramas (incluida `deploy` si la mantienes).
- Para evitar builds duplicados de PRs:
  `aws amplifygen3 env edit --deploy-on-push disable --env preview`

El backend, al estar como Blueprint de Render conectado a GitHub, ya
redepliega solo con cada push a la rama elegida.

---

## Operación y límites gratuitos

| Límite | Valor | Impacto aquí |
|--------|-------|--------------|
| Render spin-down | 15 min sin tráfico, ~1 min de arranque | Primera visita lenta tras inactividad |
| Render horas | 750 h/mes por workspace | Un servicio 24/7 usa ~744 h: cabe uno |
| Render bandwidth | 5 GB/mes | Los PDFs de muestra pesan ~10 MB |
| Neon storage / compute | 1 GB / 100 CU-h/mes | Suficiente para el catálogo de muestra |
| Neon scale-to-zero | 5 min | Primer query lento tras inactividad |
| Amplify Basic | 5 vCPU-h/mes, 100 GB, 1M req | El SSR consume de las vCPU-horas |
| Amplify PPR | `cacheComponents` degrada a SSR por petición | No bloquea; solo no hay shell estático |

Actualizar el catálogo de la demo: edita `backend/data/rulebooks/catalog.json`
(o los PDFs) en git y haz push; Render reconstruye e ingiere solo lo nuevo
(la ingesta es idempotente por SHA-256).

Reindexar a la fuerza (tras cambiar extracción/fragmentación): cambia la
huella en la tabla `games` o ejecuta `uv run python -m app.ingest --force`
desde un entorno con `DATABASE_URL` remota.
