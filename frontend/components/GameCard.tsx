"use client";

import Link from "next/link";
import { useState } from "react";
import { coverUrl } from "@/lib/api";
import type { Game } from "@/types/api";

/**
 * Square cover card (Crunchyroll style): 1:1 image with no overlays,
 * name and rulebook metadata below. Falls back to an elegant dark
 * square with the centered title when the cover is missing.
 */
export default function GameCard({ game }: { game: Game }) {
  const [imgFailed, setImgFailed] = useState(false);

  const metadata = [
    game.has_pdf === false ? null : "PDF",
    typeof game.page_count === "number" && game.page_count > 0
      ? `${game.page_count} págs.`
      : null,
  ]
    .filter(Boolean)
    .join(" · ");

  return (
    <Link href={`/games/${encodeURIComponent(game.id)}`} className="group block">
      <div className="relative aspect-square overflow-hidden rounded-md border border-white/5 bg-background-alt transition-transform duration-200 ease-out group-hover:scale-[1.03] group-hover:border-accent/40 group-hover:shadow-[0_0_20px_rgba(244,117,33,0.25)]">
        {!imgFailed ? (
          // Covers are proxied from the backend and may be absent;
          // a plain <img> degrades gracefully via onError.
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={coverUrl(game.id)}
            alt={`Portada de ${game.title}`}
            loading="lazy"
            onError={() => setImgFailed(true)}
            className="h-full w-full object-cover object-top"
          />
        ) : (
          <div className="flex h-full w-full items-center justify-center p-4">
            <span className="text-center text-sm font-semibold text-muted">
              {game.title}
            </span>
          </div>
        )}
      </div>
      <h3 className="mt-2.5 line-clamp-2 text-sm font-semibold text-white group-hover:text-[#F47521]">
        {game.title}
      </h3>
      {metadata && <p className="mt-1 text-xs text-[#A0A0A0]">{metadata}</p>}
    </Link>
  );
}

/** Dark 1:1 skeleton shown while the catalog loads. */
export function GameCardSkeleton() {
  return (
    <div aria-hidden="true">
      <div className="aspect-square animate-pulse rounded-md bg-surface" />
      <div className="mt-2.5 h-4 w-3/4 animate-pulse rounded bg-surface" />
      <div className="mt-1.5 h-3 w-1/3 animate-pulse rounded bg-surface" />
    </div>
  );
}
