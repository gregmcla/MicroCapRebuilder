/** The PM's answer as elements: paragraphs, lists, headings and bold only.
 *  Never rendered as HTML, so nothing in the answer can run or style itself. */

import { pmBlocks, type Span } from "./talkModel";

const Spans = ({ spans }: { spans: Span[] }) => (
  <>{spans.map((s, i) => (s.bold ? <b key={i}>{s.text}</b> : <span key={i}>{s.text}</span>))}</>
);

export default function PmText({ text, className }: { text: string; className?: string }) {
  return (
    <div className={className}>
      {pmBlocks(text).map((b, i) =>
        b.kind === "list" ? (
          <ul key={i}>{b.items.map((it, j) => <li key={j}><Spans spans={it} /></li>)}</ul>
        ) : b.kind === "h" ? (
          <p key={i} className="h"><b><Spans spans={b.spans} /></b></p>
        ) : (
          <p key={i}><Spans spans={b.spans} /></p>
        ),
      )}
    </div>
  );
}
