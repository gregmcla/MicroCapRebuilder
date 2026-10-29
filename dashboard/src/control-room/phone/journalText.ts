/** Text helpers for PM journal markdown on the phone. */

/** The PM's first paragraph: skips the ledger stamp, the execution record and headings. */
export function firstProse(md: string): string | null {
  const body = md.replace(/<!--MCR:BEGIN EXECUTION RECORD-->[\s\S]*?<!--MCR:END EXECUTION RECORD-->/g, "");
  for (const block of body.split(/\n\s*\n/)) {
    const text = block.trim();
    if (!text || text.startsWith(">") || text.startsWith("#") || text.startsWith("<!--") || text.startsWith("- ")) continue;
    return text.replace(/\s*\n\s*/g, " ");
  }
  return null;
}

