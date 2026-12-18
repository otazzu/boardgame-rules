"use client";

// The PDF.js worker MUST be configured in the same module that renders
// <Document>/<Page> (react-pdf >= 10). This component is loaded with
// next/dynamic({ ssr: false }) from the game room page.
import { pdfjs, Document, Page } from "react-pdf";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { pdfUrl } from "@/lib/api";
import type { ActiveCitation } from "@/types/api";
import "react-pdf/dist/Page/AnnotationLayer.css";
import "react-pdf/dist/Page/TextLayer.css";

pdfjs.GlobalWorkerOptions.workerSrc = new URL(
  "pdfjs-dist/build/pdf.worker.min.mjs",
  import.meta.url,
).toString();

const MIN_SCALE = 0.5;
const MAX_SCALE = 3;
const ZOOM_STEP = 1.25;

function escapeHtml(value: string): string {
  return value
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

/**
 * Build a customTextRenderer that wraps occurrences of `citedText`
 * in <mark> with a translucent orange/amber background. Matching is
 * case-insensitive and tolerant to text-layer fragment splitting.
 */
function makeHighlightRenderer(citedText: string) {
  const quote = citedText.trim().toLowerCase();
  return ({ str }: { str: string }) => {
    const escaped = escapeHtml(str);
    if (!quote || !str.trim()) return escaped;

    const idx = str.toLowerCase().indexOf(quote);
    if (idx !== -1) {
      return (
        escapeHtml(str.slice(0, idx)) +
        `<mark class="citation-highlight">${escapeHtml(str.slice(idx, idx + quote.length))}</mark>` +
        escapeHtml(str.slice(idx + quote.length))
      );
    }

    // The quote may span several text-layer fragments: highlight any
    // fragment fully contained in the quoted text.
    const fragment = str.trim().toLowerCase();
    if (fragment.length >= 3 && quote.includes(fragment)) {
      return `<mark class="citation-highlight">${escaped}</mark>`;
    }
    return escaped;
  };
}

/**
 * Interactive rulebook viewer: page navigation, editable page
 * indicator, zoom controls and citation-driven jump + highlight.
 */
export default function PdfViewerPane({
  gameId,
  activeCitation,
  onClearCitation,
}: {
  gameId: string;
  activeCitation: ActiveCitation | null;
  onClearCitation: () => void;
}) {
  const [numPages, setNumPages] = useState(0);
  const [pageNumber, setPageNumber] = useState(1);
  const [pageInput, setPageInput] = useState("1");
  const [scale, setScale] = useState(1);
  const [fitWidth, setFitWidth] = useState(true);
  const [containerWidth, setContainerWidth] = useState(0);
  const [loadError, setLoadError] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);

  // Adjust state during render when a new citation arrives (React's
  // documented "adjusting state when props change" pattern): jump to
  // the cited page without a cascading effect.
  const [syncedCitation, setSyncedCitation] =
    useState<ActiveCitation | null>(null);
  /**
   * Pending scroll target; the nonce lets the same page re-scroll.
   * `citation` marks jumps triggered by a citation click: those refine
   * the scroll to the highlighted fragment instead of the page top.
   */
  const [scrollReq, setScrollReq] = useState({
    page: 1,
    nonce: 0,
    citation: false,
  });
  if (activeCitation !== syncedCitation) {
    setSyncedCitation(activeCitation);
    if (activeCitation) {
      setPageNumber(activeCitation.page);
      setPageInput(String(activeCitation.page));
      setScrollReq((prev) => ({
        page: activeCitation.page,
        nonce: prev.nonce + 1,
        citation: true,
      }));
    }
  }

  // Track container width for the fit-to-width mode.
  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    const observer = new ResizeObserver((entries) => {
      const width = entries[0]?.contentRect.width ?? 0;
      setContainerWidth(width);
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  // Smooth-scroll to the requested page (buttons, editable indicator
  // or citation click). DOM-only effect: no state writes here.
  // Citation jumps first align the page top and then refine to the
  // highlighted <mark> as soon as the text layer renders it, so the
  // user always lands on the cited fragment even mid-page.
  useEffect(() => {
    const pageId = `pdf-page-${scrollReq.page}`;

    if (!scrollReq.citation) {
      let attempts = 0;
      const tryScroll = () => {
        const el = document.getElementById(pageId);
        if (el) {
          el.scrollIntoView({ behavior: "smooth", block: "start" });
        } else if (attempts++ < 10) {
          requestAnimationFrame(tryScroll);
        }
      };
      requestAnimationFrame(tryScroll);
      return;
    }

    // The text layer renders asynchronously after the page canvas, so
    // poll (within a ~2s budget) until the highlight mark exists.
    let attempts = 0;
    let pageAligned = false;
    const tryScrollToMark = () => {
      const page = document.getElementById(pageId);
      const mark = page?.querySelector(".citation-highlight");
      if (mark) {
        mark.scrollIntoView({ behavior: "smooth", block: "center" });
        return;
      }
      if (page && !pageAligned) {
        // Immediate feedback: align the page while the mark renders.
        page.scrollIntoView({ behavior: "smooth", block: "start" });
        pageAligned = true;
      }
      if (attempts++ < 120) {
        requestAnimationFrame(tryScrollToMark);
      }
    };
    requestAnimationFrame(tryScrollToMark);
  }, [scrollReq]);

  const highlightRenderer = useMemo(
    () =>
      activeCitation ? makeHighlightRenderer(activeCitation.citedText) : null,
    [activeCitation],
  );

  const zoomIn = useCallback(
    () => {
      setFitWidth(false);
      setScale((s) => Math.min(MAX_SCALE, s * ZOOM_STEP));
    },
    [],
  );
  const zoomOut = useCallback(
    () => {
      setFitWidth(false);
      setScale((s) => Math.max(MIN_SCALE, s / ZOOM_STEP));
    },
    [],
  );

  function commitPageInput(e: React.FormEvent | React.FocusEvent) {
    e.preventDefault();
    const parsed = Number.parseInt(pageInput, 10);
    if (Number.isFinite(parsed) && numPages > 0) {
      goToPage(parsed);
    } else {
      setPageInput(String(pageNumber));
    }
  }

  function goToPage(next: number) {
    if (numPages === 0) return;
    const clamped = Math.min(numPages, Math.max(1, next));
    setPageNumber(clamped);
    setPageInput(String(clamped));
    setScrollReq((prev) => ({
      page: clamped,
      nonce: prev.nonce + 1,
      citation: false,
    }));
  }

  const controlButton =
    "flex h-8 items-center justify-center rounded-md px-2 text-sm text-white transition-colors hover:bg-white/10 disabled:cursor-not-allowed disabled:opacity-30";

  return (
    <div className="flex h-full min-h-0 flex-col bg-background">
      {/* Viewer toolbar */}
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-white/5 bg-surface px-3 py-1.5">
        <div className="flex items-center gap-1">
          <button
            type="button"
            className={controlButton}
            onClick={() => goToPage(pageNumber - 1)}
            disabled={pageNumber <= 1}
            aria-label="Página anterior"
          >
            ‹
          </button>
          <form onSubmit={commitPageInput} className="flex items-center gap-1.5">
            <label className="text-xs text-muted">
              Página
              <input
                value={pageInput}
                onChange={(e) => setPageInput(e.target.value)}
                onBlur={commitPageInput}
                inputMode="numeric"
                aria-label="Número de página"
                className="mx-1.5 w-10 rounded border border-white/10 bg-background px-1 py-0.5 text-center text-xs text-white focus:border-accent focus:outline-none"
              />
            </label>
            <span className="text-xs text-muted">de {numPages || "—"}</span>
          </form>
          <button
            type="button"
            className={controlButton}
            onClick={() => goToPage(pageNumber + 1)}
            disabled={pageNumber >= numPages}
            aria-label="Página siguiente"
          >
            ›
          </button>
        </div>

        <div className="flex items-center gap-1">
          <button
            type="button"
            className={controlButton}
            onClick={zoomOut}
            aria-label="Alejar"
          >
            −
          </button>
          <span className="w-12 text-center text-xs text-muted">
            {fitWidth ? "Ancho" : `${Math.round(scale * 100)}%`}
          </span>
          <button
            type="button"
            className={controlButton}
            onClick={zoomIn}
            aria-label="Acercar"
          >
            +
          </button>
          <button
            type="button"
            className={`${controlButton} px-2.5 text-xs ${fitWidth ? "text-accent" : ""}`}
            onClick={() => setFitWidth(true)}
            aria-label="Ajustar al ancho"
            title="Ajustar al ancho"
          >
            ⇔
          </button>
          {activeCitation && (
            <button
              type="button"
              className={`${controlButton} px-2.5 text-xs text-accent hover:bg-accent/15`}
              onClick={onClearCitation}
              title="Limpiar resaltado activo"
            >
              ✕ Resaltado
            </button>
          )}
        </div>
      </div>

      {/* Pages */}
      <div ref={scrollRef} className="min-h-0 flex-1 overflow-y-auto p-4">
        {loadError && (
          <div className="rounded-md border border-white/5 bg-surface p-8 text-center">
            <p className="text-sm font-semibold text-white">
              No se pudo cargar el reglamento
            </p>
            <p className="mt-1 text-xs text-muted">
              El backend no respondió al solicitar el PDF de este juego.
            </p>
          </div>
        )}

        {!loadError && (
          <Document
            file={{ url: pdfUrl(gameId) }}
            onLoadSuccess={({ numPages: n }) => {
              setNumPages(n);
              setLoadError(false);
            }}
            onLoadError={() => setLoadError(true)}
            loading={
              <div className="space-y-4" aria-hidden="true">
                {Array.from({ length: 2 }, (_, i) => (
                  <div
                    key={i}
                    className="mx-auto h-[70vh] w-full max-w-3xl animate-pulse rounded-md bg-surface"
                  />
                ))}
              </div>
            }
            error={
              <div className="rounded-md border border-white/5 bg-surface p-8 text-center">
                <p className="text-sm font-semibold text-white">
                  No se pudo cargar el reglamento
                </p>
              </div>
            }
          >
            <div className="flex flex-col items-center gap-4">
              {Array.from({ length: numPages }, (_, i) => i + 1).map((n) => (
                <div
                  key={n}
                  id={`pdf-page-${n}`}
                  className={`shrink-0 scroll-mt-2 shadow-lg shadow-black/60 ${
                    n === activeCitation?.page
                      ? "ring-1 ring-accent/60"
                      : ""
                  }`}
                >
                  <Page
                    pageNumber={n}
                    scale={fitWidth ? undefined : scale}
                    width={
                      fitWidth && containerWidth > 0
                        ? Math.max(200, containerWidth - 8)
                        : undefined
                    }
                    customTextRenderer={
                      highlightRenderer && activeCitation?.page === n
                        ? highlightRenderer
                        : undefined
                    }
                    renderAnnotationLayer={false}
                  />
                </div>
              ))}
            </div>
          </Document>
        )}
      </div>
    </div>
  );
}
