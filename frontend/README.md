# boardgame-rules — frontend

Asistente de reglamentos de juegos de mesa: catálogo oscuro estilo streaming y sala de consulta con visor de PDF + chat con citas verificables por página.

## Stack

- Next.js (App Router) + TypeScript
- Tailwind CSS v4 (paleta oscura: `#000000`/`#0B0B0D`, superficies `#141519`, acento `#F47521`)
- `react-pdf` 11 (PDF.js) con resaltado de citas vía `customTextRenderer`
- SSE con `fetch` nativo + `ReadableStream`

## Puesta en marcha

```bash
cd frontend
npm install
cp .env.example .env.local   # NEXT_PUBLIC_API_URL=http://localhost:8000
npm run dev
```

Requiere el backend FastAPI activo (ver `../backend/`).

## Estructura

- `app/page.tsx` — catálogo con buscador en tiempo real (insensible a mayúsculas y tildes)
- `app/games/[gameId]/` — sala de reglas: split view PDF/chat con pestañas en móvil
- `components/` — `Brand`, `NavbarSearch`, `GameCard`, `PdfViewerPane`, `ChatPane`, `CitationBadge`
- `lib/api.ts` — cliente API (sesión anónima `X-Session-ID`, parser SSE)
- `types/api.ts` — tipos compartidos del contrato

## Verificación

```bash
npm run lint
npm run build
```
