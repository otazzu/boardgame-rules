"use client";

// The PDF.js worker MUST be configured in the same module that renders
// <Document>/<Page> (react-pdf >= 10). This component is loaded with
// next/dynamic({ ssr: false }) from the game room page.
import { pdfjs, Document, Page } from "react-pdf";
import type { DocumentProps } from "react-pdf";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { pdfUrl } from "@/lib/api";
import {
  buildHighlightPlan,
  renderHighlightedText,
  type HighlightPlan,
} from "@/lib/highlight";
import type { ActiveCitation } from "@/types/api";
import "react-pdf/dist/Page/AnnotationLayer.css";
import "react-pdf/dist/Page/TextLayer.css";

pdfjs.GlobalWorkerOptions.workerSrc = new URL(
  "pdfjs-dist/build/pdf.worker.min.mjs",
  import.meta.url,
).toString();

// PDF.js decodes JPEG 2000 (JPX) and JBIG2 images with WebAssembly.
// Bundlers copy the worker but not its sibling `.wasm` files, so without
// `wasmUrl` those images fail to decode and pages render with black gaps.
const PDF_OPTIONS = { wasmUrl: "/pdfjs/wasm/" };

const MIN_SCALE = 0.5;
const MAX_SCALE = 3;
const ZOOM_STEP = 1.25;

type PdfDocument = Parameters<NonNullable<DocumentProps["onLoadSuccess"]>>[0];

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
  const [pdfDoc, setPdfDoc] = useState<PdfDocument | null>(null);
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

  // Resolve which text items of the cited page make up the quote. The
  // plan is keyed to the citation so a stale plan is never applied
  // (no synchronous state reset needed when the citation clears).
  const [highlightState, setHighlightState] = useState<{
    page: number;
    citedText: string;
    plan: HighlightPlan;
  } | null>(null);
  useEffect(() => {
    if (!pdfDoc || !activeCitation) return;
    const { page, citedText } = activeCitation;
    let cancelled = false;
    pdfDoc
      .getPage(page)
      .then((pdfPage) => pdfPage.getTextContent())
      .then((content) => {
        if (cancelled) return;
        setHighlightState({
          page,
          citedText,
          plan: buildHighlightPlan(content.items, citedText),
        });
      })
      .catch(() => {
        if (!cancelled) setHighlightState(null);
      });
    return () => {
      cancelled = true;
    };
  }, [pdfDoc, activeCitation]);

  const highlightPlan =
    activeCitation &&
    highlightState &&
    highlightState.page === activeCitation.page &&
    highlightState.citedText === activeCitation.citedText
      ? highlightState.plan
      : null;

  const highlightRenderer = useMemo(() => {
    if (!highlightPlan) return undefined;
    return ({ str, itemIndex }: { str: string; itemIndex: number }) =>
      renderHighlightedText(str, highlightPlan.get(itemIndex));
  }, [highlightPlan]);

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
    <div
      className="flex h-full min-h-0 flex-col bg-background"
      data-pdf-viewer="root"
    >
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
            options={PDF_OPTIONS}
            onLoadSuccess={(doc) => {
              setNumPages(doc.numPages);
              setPdfDoc(doc);
              setLoadError(false);
            }}
            onLoadError={() => {
              setPdfDoc(null);
              setLoadError(true);
            }}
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
