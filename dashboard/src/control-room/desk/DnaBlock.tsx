/** The desk's DNA, the mandate the PM trades under. The text folds to a few
 *  lines (set in CSS); the toggle appears only when the fold hides something.
 *  Trade Review reuses it for the PM's thesis by passing `label` and `text`. */

import { useEffect, useRef, useState } from "react";

export default function DnaBlock({
  config,
  className = "sideblock",
  label = "Portfolio DNA",
  text: given,
}: {
  config?: Record<string, unknown> | undefined;
  className?: string;
  label?: string;
  text?: string;
}) {
  const [open, setOpen] = useState(false);
  const [clipped, setClipped] = useState(false);
  const text = useRef<HTMLParagraphElement>(null);
  const raw = given ?? config?.strategy_dna ?? config?.dna;
  const dna = typeof raw === "string" ? raw.trim() : "";

  useEffect(() => {
    const node = text.current;
    if (!node || open) return;
    const observer = new ResizeObserver(() => setClipped(node.scrollHeight > node.clientHeight + 1));
    observer.observe(node);
    return () => observer.disconnect();
  }, [open, dna]);

  return (
    <div className={`${className} dnablock`}>
      <span className="microlabel">{label}</span>
      {dna ? (
        <>
          <p ref={text} className={`dnatext${open ? "" : " folded"}`}>{dna}</p>
          {clipped || open ? (
            <button type="button" className="dnatoggle" aria-expanded={open} onClick={() => setOpen((v) => !v)}>
              {open ? "Show less" : "Show all"}
            </button>
          ) : null}
        </>
      ) : (
        <p className="dnatext">No DNA recorded for this desk.</p>
      )}
    </div>
  );
}
