import Link from "next/link";

/**
 * boardgame-rules brand: icon + wordmark with the orange accent detail.
 * Rendered as a link when `href` is provided.
 */
export default function Brand({
  href,
  compact = false,
}: {
  href?: string;
  compact?: boolean;
}) {
  const content = (
    <span className="flex items-center gap-2">
      <svg
        viewBox="0 0 24 24"
        className="h-6 w-6 shrink-0"
        fill="none"
        aria-hidden="true"
      >
        <rect
          x="3"
          y="3"
          width="18"
          height="18"
          rx="4"
          stroke="#F47521"
          strokeWidth="2"
        />
        <circle cx="8.5" cy="8.5" r="1.6" fill="#FFFFFF" />
        <circle cx="15.5" cy="15.5" r="1.6" fill="#FFFFFF" />
        <circle cx="15.5" cy="8.5" r="1.6" fill="#F47521" />
        <circle cx="8.5" cy="15.5" r="1.6" fill="#F47521" />
      </svg>
      <span
        className={`font-semibold tracking-tight text-white ${
          compact ? "text-sm" : "text-base"
        }`}
      >
        boardgame
        <span className="text-accent">-rules</span>
      </span>
    </span>
  );

  if (href) {
    return (
      <Link href={href} className="transition-opacity hover:opacity-80">
        {content}
      </Link>
    );
  }
  return content;
}
