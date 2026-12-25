/**
 * Map a quoted fragment onto PDF.js text items so the viewer can
 * highlight it even when the quote spans several text-layer items
 * (line breaks, table cells rendered as separate fragments, etc.).
 *
 * `cited_text` is extracted by the backend (PyMuPDF) while the text layer
 * comes from PDF.js, so the two can differ in whitespace, punctuation and
 * ligature placeholders. Matching therefore compares only letters and
 * digits and maps every normalized character back to its source item and
 * offset in the original string.
 */

export type HighlightRange = { start: number; end: number };

/** Per text item (by itemIndex) character ranges to wrap in <mark>. */
export type HighlightPlan = Map<number, HighlightRange[]>;

type TextItemLike = { str: string; hasEOL?: boolean };

interface SourceRef {
  itemIndex: number;
  start: number;
  end: number;
}

const MATCHABLE_CHAR = /[\p{L}\p{N}]/u;

function normalizeForMatch(value: string): string {
  let normalized = "";
  for (const ch of value.normalize("NFKC").toLowerCase()) {
    if (MATCHABLE_CHAR.test(ch)) normalized += ch;
  }
  return normalized;
}

/**
 * Longest contiguous character stretch shared by both strings.
 * Used only as a conservative fallback: it keeps the highlight in one
 * place instead of marking every loose word that appears in the quote.
 */
function longestCommonSubstring(
  pageText: string,
  quote: string,
): { start: number; end: number; length: number } | null {
  if (!pageText || !quote) return null;
  let previous = new Uint32Array(quote.length + 1);
  let current = new Uint32Array(quote.length + 1);
  let bestLength = 0;
  let bestEnd = 0;
  for (let i = 1; i <= pageText.length; i++) {
    const pageChar = pageText.charCodeAt(i - 1);
    for (let j = 1; j <= quote.length; j++) {
      if (pageChar === quote.charCodeAt(j - 1)) {
        const length = previous[j - 1] + 1;
        current[j] = length;
        if (length > bestLength) {
          bestLength = length;
          bestEnd = i;
        }
      } else {
        current[j] = 0;
      }
    }
    [previous, current] = [current, previous];
  }
  if (bestLength === 0) return null;
  return { start: bestEnd - bestLength, end: bestEnd, length: bestLength };
}

export function buildHighlightPlan(
  items: ReadonlyArray<TextItemLike | { type: string }>,
  citedText: string,
): HighlightPlan {
  const plan: HighlightPlan = new Map();
  const quote = normalizeForMatch(citedText);
  if (!quote) return plan;

  // Rebuild the page text in content order using the same normalized
  // alphabet as the quote, keeping a source map back to each text item.
  let text = "";
  const sources: Array<SourceRef | null> = [];
  items.forEach((item, itemIndex) => {
    if (!("str" in item)) return;
    let offset = 0;
    for (const ch of item.str) {
      const start = offset;
      offset += ch.length;
      const normalized = ch.normalize("NFKC").toLowerCase();
      for (const unit of normalized) {
        if (!MATCHABLE_CHAR.test(unit)) continue;
        text += unit;
        sources.push({ itemIndex, start, end: offset });
      }
    }
  });
  if (!text) return plan;

  let matchStart = text.indexOf(quote);
  let matchEnd = matchStart + quote.length;
  if (matchStart === -1) {
    // Fallback for quotes the extractors rendered differently: keep only
    // the single longest contiguous shared stretch, and only when it is a
    // meaningful part of the quote. Never scatter isolated fragments.
    const common = longestCommonSubstring(text, quote);
    const minimum = Math.max(12, Math.ceil(quote.length * 0.5));
    if (!common || common.length < minimum) return plan;
    matchStart = common.start;
    matchEnd = common.end;
  }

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
  if (ranges.size === 0) return plan;

  let firstItem = Number.POSITIVE_INFINITY;
  let lastItem = -1;
  for (const itemIndex of ranges.keys()) {
    firstItem = Math.min(firstItem, itemIndex);
    lastItem = Math.max(lastItem, itemIndex);
  }
  // Spaces and punctuation are ignored during matching; mark the text
  // items that sit between the matched words so the highlight reads as
  // one continuous block instead of disconnected word boxes.
  for (let itemIndex = firstItem; itemIndex <= lastItem; itemIndex++) {
    if (ranges.has(itemIndex)) continue;
    const item = items[itemIndex];
    if (item && "str" in item && item.str.length > 0) {
      ranges.set(itemIndex, { start: 0, end: item.str.length });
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
