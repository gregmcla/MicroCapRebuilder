/** Observed text is evidence of a mention, never a trade or hidden attention. */
export interface AttentionBeat {
  id: number;
  text: string;
  tickers: string[];
  at: number;
}

export function freshSuffix(previous: string, next: string): string {
  if (!previous) return next;
  if (previous === next) return "";
  // Prefix-function finds the longest overlap in linear time, including the
  // provider's rolling 6k window. A disconnected window is treated as catch-up.
  const joined = `${next}\0${previous}`;
  const prefix = new Uint32Array(joined.length);
  for (let i = 1; i < joined.length; i++) {
    let j = prefix[i - 1];
    while (j && joined[i] !== joined[j]) j = prefix[j - 1];
    if (joined[i] === joined[j]) j++;
    prefix[i] = j;
  }
  return next.slice(Math.min(next.length, prefix[joined.length - 1]));
}

export function textMentions(text: string, known: string[]): string[] {
  const universe = new Set(known);
  const found: string[] = [];
  for (const match of text.matchAll(
    /(?:\$)?\b[A-Z][A-Z0-9]*(?:[.-][A-Z0-9]+)*\b/g,
  )) {
    const token = match[0],
      ticker = token.replace(/^\$/, "");
    if (!universe.has(ticker) || found.includes(ticker)) continue;
    // Common prose acronyms and one-letter symbols need an explicit $ marker.
    if (
      !token.startsWith("$") &&
      (ticker.length === 1 ||
        ["IT", "ON", "ALL", "ARE", "FOR", "PM", "AI", "EV", "CASH"].includes(
          ticker,
        ))
    )
      continue;
    found.push(ticker);
  }
  return found;
}

export function narrativeBeats(text: string, known: string[]): AttentionBeat[] {
  // Split at prose boundaries, preserving decimal prices and BRK.B symbols.
  const sentences =
    text.match(/[^\n]+?(?:[.!?](?=\s+[A-Z"“]|\s*$)|\n|$)/gm) ?? [];
  return sentences.flatMap((sentence, id) => {
    const tickers = textMentions(sentence, known);
    return tickers.length
      ? [{ id, text: sentence.trim(), tickers, at: 0 }]
      : [];
  });
}

/** Include every sentence touched by a receipt, including a ticker split across
 * chunks. Incomplete final words wait for a delimiter before becoming mentions. */
export function freshNarrative(
  previous: string,
  next: string,
  known: string[],
): AttentionBeat[] {
  const delta = freshSuffix(previous, next);
  if (!delta) return [];
  const start = next.length - delta.length;
  const complete = /[\s.,;:!?)}\]]$/.test(next)
    ? next
    : next.replace(/[^\s.,;:!?)}\]]+$/, "");
  if (complete.length <= start) return [];
  const sentences = [
    ...complete.matchAll(/[^\n]+?(?:[.!?](?=\s+[A-Z"“]|\s*$)|\n|$)/gm),
  ];
  return sentences.flatMap((match, id) => {
    if (match.index + match[0].length <= start) return [];
    const tickers = textMentions(match[0], known);
    return tickers.length
      ? [{ id, text: match[0].trim(), tickers, at: 0 }]
      : [];
  });
}
