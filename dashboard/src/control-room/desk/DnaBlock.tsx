/** The desk's DNA, the mandate the PM trades under, in the side panel.
 *  Long mandates fold to a few lines with a toggle. */

import { useState } from "react";

const FOLD_AT = 360;

export default function DnaBlock({ config }: { config: Record<string, unknown> | undefined }) {
  const [open, setOpen] = useState(false);
  const raw = config?.strategy_dna ?? config?.dna;
  const dna = typeof raw === "string" ? raw.trim() : "";
  const long = dna.length > FOLD_AT;
  return (
    <div className="sideblock dnablock">
      <span className="microlabel">Portfolio DNA</span>
      {dna ? (
        <>
          <p className={`dnatext${long && !open ? " folded" : ""}`}>{dna}</p>
          {long ? (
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
