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


/** Splits a journal entry into the PM's prose and the system's ledger record
 *  (the "ledger at write time" stamp and the execution record), so a phone can
 *  show the prose first and fold the record below it. */
export function splitJournal(md: string): { prose: string; ledger: string } {
  const ledger: string[] = [];
  const withoutRecord = md.replace(/<!--MCR:BEGIN EXECUTION RECORD-->[\s\S]*?<!--MCR:END EXECUTION RECORD-->/g, (block) => {
    ledger.push(block);
    return "";
  });
  const prose = withoutRecord
    .split(/\n\s*\n/)
    .filter((para) => {
      const stamp = /^>\s*`\[(LEDGER|EXECUTION RECORD)/.test(para.trim());
      if (stamp) ledger.unshift(para);
      return !stamp;
    })
    .join("\n\n");
  return { prose: prose.trim(), ledger: ledger.join("\n\n") };
}
