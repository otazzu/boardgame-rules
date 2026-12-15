"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Brand from "@/components/Brand";
import GameCard, { GameCardSkeleton } from "@/components/GameCard";
import NavbarSearch from "@/components/NavbarSearch";
import { fetchGames, normalizeForSearch } from "@/lib/api";
import type { Game } from "@/types/api";

export default function CatalogPage() {
  const [games, setGames] = useState<Game[] | null>(null);
  const [error, setError] = useState(false);
  const [query, setQuery] = useState("");
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    fetchGames(controller.signal)
      .then((data) => {
        setGames(data);
        setError(false);
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setError(true);
      });
    return () => controller.abort();
  }, [reloadKey]);

  const filtered = useMemo(() => {
    if (!games) return [];
    const q = normalizeForSearch(query.trim());
    if (!q) return games;
    return games.filter((game) =>
      normalizeForSearch(`${game.title} ${game.slug ?? ""}`).includes(q),
    );
  }, [games, query]);

  const retry = useCallback(() => setReloadKey((k) => k + 1), []);

  return (
    <div className="min-h-screen bg-background">
      <header className="sticky top-0 z-20 border-b border-white/5 bg-background/90 backdrop-blur">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-4 px-4 py-3 sm:px-6">
          <Brand />
          <NavbarSearch value={query} onChange={setQuery} />
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-4 pt-10 pb-16 sm:px-6">
        <section className="mb-8">
          <h1 className="text-2xl font-bold tracking-tight text-white sm:text-3xl">
            Explora los reglamentos
          </h1>
          <p className="mt-2 text-sm text-muted">
            Elige un juego para consultar sus reglas con citas verificables
            página a página.
          </p>
        </section>

        {error && (
          <div
            role="alert"
            className="rounded-md border border-accent/30 bg-surface p-6 text-center"
          >
            <p className="text-sm font-semibold text-white">
              No se pudo conectar con el backend
            </p>
            <p className="mt-1 text-xs text-muted">
              Comprueba que la API esté activa en{" "}
              <code className="text-accent">NEXT_PUBLIC_API_URL</code>.
            </p>
            <button
              type="button"
              onClick={retry}
              className="mt-4 rounded-full bg-accent px-5 py-2 text-sm font-semibold text-black transition-opacity hover:opacity-90"
            >
              Reintentar
            </button>
          </div>
        )}

        {!error && games === null && (
          <div className="grid grid-cols-2 gap-6 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5">
            {Array.from({ length: 10 }, (_, i) => (
              <GameCardSkeleton key={i} />
            ))}
          </div>
        )}

        {!error && games !== null && filtered.length === 0 && (
          <div className="rounded-md border border-white/5 bg-surface p-10 text-center">
            <p className="text-sm font-semibold text-white">
              {query
                ? `Sin resultados para «${query}»`
                : "Todavía no hay juegos indexados"}
            </p>
            <p className="mt-1 text-xs text-muted">
              {query
                ? "Prueba con otro nombre o limpia la búsqueda."
                : "Ejecuta la ingesta de reglamentos en el backend."}
            </p>
          </div>
        )}

        {!error && filtered.length > 0 && (
          <div className="grid grid-cols-2 gap-6 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5">
            {filtered.map((game) => (
              <GameCard key={game.id} game={game} />
            ))}
          </div>
        )}
      </main>
    </div>
  );
}
