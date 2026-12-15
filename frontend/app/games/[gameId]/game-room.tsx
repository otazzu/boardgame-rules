"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import Brand from "@/components/Brand";
import ChatPane from "@/components/ChatPane";
import { fetchGames, resetConversation } from "@/lib/api";
import type { ActiveCitation, Citation } from "@/types/api";

// react-pdf requires skipping SSR (PDF.js worker is browser-only).
const PdfViewerPane = dynamic(() => import("@/components/PdfViewerPane"), {
  ssr: false,
  loading: () => (
    <div className="flex h-full items-center justify-center bg-background">
      <div className="h-[70vh] w-full max-w-3xl animate-pulse rounded-md bg-surface" />
    </div>
  ),
});

/**
 * Rules room: fixed topbar + 50/50 split view (PDF left, chat right)
 * on desktop; tabbed view (Reglamento / Chat) on mobile and tablet.
 */
export default function GameRoom({ gameId }: { gameId: string }) {
  const [gameTitle, setGameTitle] = useState<string | null>(null);
  const [activeCitation, setActiveCitation] = useState<ActiveCitation | null>(
    null,
  );
  const [mobileView, setMobileView] = useState<"pdf" | "chat">("pdf");
  /** Bumped after "Nueva partida" to remount and reload the chat. */
  const [conversationKey, setConversationKey] = useState(0);
  const [resetting, setResetting] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    fetchGames(controller.signal)
      .then((games) => {
        const game = games.find((g) => g.id === gameId);
        setGameTitle(game?.title ?? null);
      })
      .catch(() => {
        /* Topbar falls back to a generic title when the API is down. */
      });
    return () => controller.abort();
  }, [gameId]);

  const handleCitationSelect = useCallback((citation: Citation) => {
    setActiveCitation({ page: citation.page, citedText: citation.cited_text });
    // On mobile, jump to the rulebook tab so the highlight is visible.
    setMobileView("pdf");
  }, []);

  async function handleNewGame() {
    if (resetting) return;
    setResetting(true);
    try {
      await resetConversation(gameId);
      setActiveCitation(null);
      setConversationKey((k) => k + 1);
      setMobileView("chat");
    } catch {
      /* Keep the current conversation when the reset fails. */
    } finally {
      setResetting(false);
    }
  }

  const tabClass = (active: boolean) =>
    `flex-1 py-2 text-sm font-medium transition-colors ${
      active ? "border-b-2 border-accent text-white" : "text-muted hover:text-white"
    }`;

  return (
    <div className="flex h-screen flex-col overflow-hidden bg-background">
      {/* Fixed topbar */}
      <header className="flex h-14 shrink-0 items-center justify-between gap-3 border-b border-white/5 bg-surface px-4">
        <div className="flex min-w-0 items-center gap-3">
          <Link
            href="/"
            className="group flex shrink-0 items-center gap-2 rounded-full border border-white/15 bg-background/60 py-1.5 pr-3.5 pl-2.5 text-sm text-white transition-colors hover:border-accent hover:bg-accent/10 hover:text-accent"
            aria-label="Volver al catálogo"
          >
            <span
              aria-hidden="true"
              className="flex h-6 w-6 items-center justify-center rounded-full bg-white/10 text-base leading-none transition-colors group-hover:bg-accent/20"
            >
              ←
            </span>
            <Brand compact />
          </Link>
          <span className="hidden h-5 w-px bg-white/10 sm:block" aria-hidden="true" />
          <h1 className="truncate text-sm font-semibold text-white">
            {gameTitle ?? "Reglamento"}
          </h1>
        </div>
        <button
          type="button"
          onClick={handleNewGame}
          disabled={resetting}
          className="shrink-0 rounded-full border border-accent px-4 py-1.5 text-xs font-semibold text-accent transition-colors hover:bg-accent hover:text-black disabled:cursor-not-allowed disabled:opacity-50"
        >
          {resetting ? "Reiniciando…" : "Nueva partida"}
        </button>
      </header>

      {/* Mobile/tablet tabs */}
      <nav className="flex shrink-0 border-b border-white/5 bg-surface lg:hidden">
        <button type="button" className={tabClass(mobileView === "pdf")} onClick={() => setMobileView("pdf")}>
          Reglamento
        </button>
        <button type="button" className={tabClass(mobileView === "chat")} onClick={() => setMobileView("chat")}>
          Chat
        </button>
      </nav>

      {/* Split view */}
      <main className="grid min-h-0 flex-1 grid-cols-1 lg:grid-cols-2">
        <section
          aria-label="Visor del reglamento"
          className={`min-h-0 ${mobileView === "pdf" ? "flex" : "hidden"} flex-col lg:flex`}
        >
          <div className="min-h-0 flex-1 border-r border-white/5">
            <PdfViewerPane
              gameId={gameId}
              activeCitation={activeCitation}
              onClearCitation={() => setActiveCitation(null)}
            />
          </div>
        </section>
        <section
          aria-label="Chat de reglas"
          className={`min-h-0 ${mobileView === "chat" ? "flex" : "hidden"} flex-col lg:flex`}
        >
          <div className="min-h-0 flex-1">
            <ChatPane
              key={conversationKey}
              gameId={gameId}
              activeCitation={activeCitation}
              onCitationSelect={handleCitationSelect}
            />
          </div>
        </section>
      </main>
    </div>
  );
}
