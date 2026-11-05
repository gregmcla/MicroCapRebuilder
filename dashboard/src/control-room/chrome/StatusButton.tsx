/** Bottom-strip Status button: the integrity lights in one control. Closed, it
 *  shows the worst light and any warnings; open, every light with a line per
 *  desk that is not clean. */
import { useEffect, useRef, useState } from "react";
import { to } from "../router";
import { useFocusPid } from "./useFocusPid";
import { useIntegrity, type IntegrityLight } from "./useIntegrity";

const RANK = { fault: 3, warn: 2, info: 1, ok: 0, off: 0 } as const;

/** `SCAN 4✓ 1⚠` reads Scan: 4 of 5 OK. */
function plainWord(l: IntegrityLight): string {
  const name = l.key[0].toUpperCase() + l.key.slice(1);
  const m = /(\d+)✓ (\d+)⚠/.exec(l.label);
  return m ? `${name}: ${m[1]} of ${Number(m[1]) + Number(m[2])} OK` : `${name}: Needs a Look`;
}

/** Desktop: the same lights as a link to where their detail now lives. */
export function StatusLink() {
  const lights = useIntegrity();
  const focusPid = useFocusPid();
  const warnings = lights.filter((l) => l.led !== "ok");
  return (
    <a className="statuslink" href={to.operations(focusPid ?? undefined)} title="Quotes, scan, portfolios and ledgers, in Operations">
      {warnings.length ? warnings.map(plainWord).join("  ") : "All Clear"}
    </a>
  );
}

export default function StatusButton() {
  const lights = useIntegrity();
  const [open, setOpen] = useState(false);
  const [anchor, setAnchor] = useState<{ right: number; bottom: number } | null>(null);
  const button = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const worst = lights.reduce((w, l) => (RANK[l.led] > RANK[w] ? l.led : w), lights[0]?.led ?? "ok");
  const warnings = lights.filter((l) => l.led !== "ok");

  useEffect(() => {
    if (!open) return;
    const close = (e: Event) => {
      if (e instanceof KeyboardEvent ? e.key === "Escape" : !panel.current?.contains(e.target as Node) && !button.current?.contains(e.target as Node))
        setOpen(false);
    };
    // The panel is placed once, on open; a resized window would strand it.
    const dismiss = () => setOpen(false);
    document.addEventListener("pointerdown", close);
    document.addEventListener("keydown", close);
    window.addEventListener("resize", dismiss);
    return () => {
      document.removeEventListener("pointerdown", close);
      document.removeEventListener("keydown", close);
      window.removeEventListener("resize", dismiss);
    };
  }, [open]);

  const toggle = () => {
    // The strip clips overflow, so the panel is fixed to the viewport above the button.
    const r = button.current?.getBoundingClientRect();
    if (r) setAnchor({ right: window.innerWidth - r.right, bottom: window.innerHeight - r.top + 8 });
    setOpen((o) => !o);
  };

  return (
    <>
      <button
        ref={button}
        type="button"
        className={`statusbtn${open ? " on" : ""}`}
        aria-expanded={open}
        aria-haspopup="dialog"
        onClick={toggle}
        title="Quotes, scan, portfolios and ledgers"
      >
        <span className={`led ${worst}`} aria-hidden="true" />
        {warnings.length ? warnings.map((l) => l.label).join("  ") : "Status ✓"}
      </button>
      {open && anchor && (
        <div ref={panel} className="statuspanel" role="dialog" aria-label="System Status" style={anchor}>
          {lights.map((light) => (
            <section key={light.key}>
              <h4>
                <span className={`led ${light.led}`} aria-hidden="true" />
                {light.label}
              </h4>
              {light.detail.map((line) => (
                <p key={line}>{line}</p>
              ))}
            </section>
          ))}
        </div>
      )}
    </>
  );
}
