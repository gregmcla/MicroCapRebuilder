import { describe, expect, it } from "vitest";
import { journalHtml } from "../journalHtml";

describe("journalHtml — system-generated bands are labeled, content escaped", () => {
  it("renders the machine stamp band", () => {
    const html = journalHtml("> `[LEDGER AT WRITE TIME 2026-07-29: 23 open position(s)]`");
    expect(html).toContain('<span class="stamp">');
    expect(html).toContain("LEDGER AT WRITE TIME");
  });
  it("renders the execution record band", () => {
    const html = journalHtml(
      ["<!--MCR:BEGIN EXECUTION RECORD-->", "> EXECUTED · BUY 7000 CSX", "<!--MCR:END-->"].join("\n"),
    );
    expect(html).toContain('<span class="execblock">');
    expect(html).toContain("EXECUTED · BUY 7000 CSX");
  });
  it("escapes HTML in prose", () => {
    const html = journalHtml("a <script>alert(1)</script> day");
    expect(html).not.toContain("<script>");
    expect(html).toContain("&lt;script&gt;");
  });
  it("converts headings and emphasis", () => {
    const html = journalHtml("## Thesis\n**bold** and *em*");
    expect(html).toContain("<h4>Thesis</h4>");
    expect(html).toContain("<strong>bold</strong>");
    expect(html).toContain("<em>em</em>");
  });
});
