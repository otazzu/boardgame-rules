"use client";

import type { Citation } from "@/types/api";

/**
 * Clickable citation badge shown under assistant messages
 * (e.g. "Pág. 12"). Clicking jumps to the page in the PDF viewer
 * and highlights the cited fragment. Tooltip shows the cited text.
 */
export default function CitationBadge({
  citation,
  active,
  onClick,
}: {
  citation: Citation;
  active: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      title={citation.cited_text}
      aria-label={`Ir a la página ${citation.page} y resaltar la cita`}
      className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-medium transition-colors ${
        active
          ? "border-accent bg-accent/15 text-accent"
          : "border-white/15 bg-surface text-muted hover:border-accent hover:text-accent"
      }`}
    >
      <svg viewBox="0 0 12 12" className="h-3 w-3" aria-hidden="true">
        <path
          d="M2 3h8M2 6h8M2 9h5"
          stroke="currentColor"
          strokeWidth="1.4"
          strokeLinecap="round"
        />
      </svg>
      Pág. {citation.page}
    </button>
  );
}
