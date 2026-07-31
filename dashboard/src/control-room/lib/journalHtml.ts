/** Journal prose renderer — port of the prototype md() (portfolio.html:45-60).
 *  Machine stamps and execution records become labeled system-generated bands;
 *  everything else is escaped before the minimal strong/em conversion. */

function esc(s: string): string {
  return String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

export function journalHtml(src: string): string {
  const lines = src.split("\n");
  const out: string[] = [];
  let inExec = false;
  let buf: string[] = [];
  const flush = () => {
    if (buf.length) {
      out.push("<p>" + buf.join(" ") + "</p>");
      buf = [];
    }
  };
  for (const raw of lines) {
    const l = raw.trim();
    if (l.startsWith("<!--MCR:BEGIN")) {
      flush();
      inExec = true;
      out.push('<span class="execblock">');
      continue;
    }
    if (l.startsWith("<!--MCR:END")) {
      out.push("</span>");
      inExec = false;
      continue;
    }
    if (inExec) {
      out.push(esc(l.replace(/^>\s?/, "").replace(/`/g, "")) + "<br>");
      continue;
    }
    if (!l) {
      flush();
      continue;
    }
    if (l.startsWith("> `[LEDGER")) {
      flush();
      out.push('<span class="stamp">' + esc(l.replace(/^>\s?`?|`$/g, "")) + "</span>");
      continue;
    }
    if (l.startsWith("# ")) {
      flush();
      out.push("<h4>" + esc(l.slice(2)) + "</h4>");
      continue;
    }
    if (l.startsWith("## ")) {
      flush();
      out.push("<h4>" + esc(l.slice(3)) + "</h4>");
      continue;
    }
    buf.push(
      esc(l.replace(/^[-*]\s+/, "· "))
        .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
        .replace(/\*(.+?)\*/g, "<em>$1</em>"),
    );
  }
  flush();
  return out.join("");
}
