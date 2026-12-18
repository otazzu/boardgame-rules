/**
 * Map a quoted fragment onto PDF.js text items so the viewer can
 * highlight it even when the quote spans several text-layer items
 * (line breaks, table cells rendered as separate fragments, etc.).
 */

export type HighlightRange = { start: number; end: number };

/** Per text item (by itemIndex) character ranges to wrap in <mark>. */
export type HighlightPlan = Map<number, HighlightRange[]>;

type TextItemLike = { str: string; hasEOL?: boolean };

function normalizeWhitespace(value: string): string {
  return value.replace(/\s+/g, " ").trim();
}

function normalizeForMatch(value: string): string {
  return normalizeWhitespace(value.normalize("NFKC").toLowerCase());
}

interface SourceRef {
  itemIndex: number;
  start: number;
  end: number;
}

export function buildHighlightPlan(
  items: ReadonlyArray<TextItemLike | { type: string }>,
  citedText: string,
): HighlightPlan {
  const plan: HighlightPlan = new Map();
  const quote = normalizeForMatch(citedText);
  if (!quote) return plan;

  // Rebuild the page text in content order, collapsing whitespace the
  // same way as the quote, and map each normalized UTF-16 unit back to
  // the text item and offset that produced it.
  let text = "";
  const sources: Array<SourceRef | null> = [];
  const push = (unit: string, source: SourceRef | null) => {
    for (let u = 0; u < unit.length; u++) {
      text += unit[u];
      sources.push(source);
    }
  };
  const pushSpace = () => {
    if (text.length > 0 && !text.endsWith(" ")) push(" ", null);
  };

  items.forEach((item, itemIndex) => {
    if (!("str" in item)) return;
    let offset = 0;
    for (const ch of item.str) {
      const start = offset;
      offset += ch.length;
      const normalized = ch.normalize("NFKC").toLowerCase();
      if (!normalized) continue;
      if (/\s/.test(normalized)) {
        pushSpace();
      } else {
        push(normalized, { itemIndex, start, end: offset });
      }
    }
    // A line break ends the item's text; treat it as a space so quotes
    // joined across lines still line up.
    if (item.hasEOL) pushSpace();
  });

  const matchStart = text.indexOf(quote);
  if (matchStart === -1) {
    // Fallback for quotes we could not align in reading order: mark any
    // text fragment fully contained in the quote (old behavior).
    items.forEach((item, itemIndex) => {
      if (!("str" in item)) return;
      const fragment = normalizeForMatch(item.str);
      if (fragment.length >= 3 && quote.includes(fragment)) {
        plan.set(itemIndex, [{ start: 0, end: item.str.length }]);
      }
    });
    return plan;
  }

  const matchEnd = matchStart + quote.length;
  const ranges = new Map<number, HighlightRange>();
  for (let i = matchStart; i < matchEnd; i++) {
    const source = sources[i];
    if (!source) continue;
    const existing = ranges.get(source.itemIndex);
    if (existing) {
      existing.start = Math.min(existing.start, source.start);
      existing.end = Math.max(existing.end, source.end);
    } else {
      ranges.set(source.itemIndex, { start: source.start, end: source.end });
    }
  }
  for (const [itemIndex, range] of ranges) {
    plan.set(itemIndex, [range]);
  }
  return plan;
}

function escapeHtml(value: string): string {
  return value
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

export function renderHighlightedText(
  str: string,
  ranges: HighlightRange[] | undefined,
): string {
  if (!ranges || ranges.length === 0) return escapeHtml(str);
  let html = "";
  let cursor = 0;
  for (const { start, end } of ranges) {
    const from = Math.max(cursor, Math.min(start, str.length));
    const to = Math.max(from, Math.min(end, str.length));
    html += escapeHtml(str.slice(cursor, from));
    if (to > from) {
      html += `<mark class="citation-highlight">${escapeHtml(str.slice(from, to))}</mark>`;
    }
    cursor = to;
  }
  return html + escapeHtml(str.slice(cursor));
}
