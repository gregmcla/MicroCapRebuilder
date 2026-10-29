/** Bottom sheet for phone tasks: slides up over the page, closes on the scrim,
 *  on a drag down from the grabber, on Escape, and on the phone's Back. */

import { useEffect, useRef, type ReactNode } from "react";

// A sheet closed by the page pops its own history entry; that pop must not
// close a sheet opened in the same moment (Fleet ⋯ → Status).
let ownPops = 0;

export default function Sheet({
  open,
  onClose,
  label,
  tall = false,
  children,
}: {
  open: boolean;
  onClose: () => void;
  label: string;
  tall?: boolean;
  children: ReactNode;
}) {
  const panel = useRef<HTMLDivElement>(null);
  const opener = useRef<Element | null>(null);
  const closing = useRef(onClose);
  useEffect(() => {
    closing.current = onClose;
  });

  // Back closes the sheet: one history entry per open sheet.
  useEffect(() => {
    if (!open) return;
    opener.current = document.activeElement;
    window.history.pushState({ phoneSheet: true }, "");
    const onPop = () => {
      if (ownPops > 0) return;
      closing.current();
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") closing.current();
    };
    window.addEventListener("popstate", onPop);
    window.addEventListener("keydown", onKey);
    panel.current?.focus();
    return () => {
      window.removeEventListener("popstate", onPop);
      window.removeEventListener("keydown", onKey);
      if ((window.history.state as { phoneSheet?: boolean } | null)?.phoneSheet) {
        ownPops += 1;
        // Clear the mark once this pop has been dispatched to every listener.
        window.addEventListener("popstate", () => window.setTimeout(() => (ownPops = Math.max(0, ownPops - 1)), 0), { once: true });
        window.history.back();
      }
      (opener.current as HTMLElement | null)?.focus?.();
    };
  }, [open]);

  // Drag the grabber down to dismiss.
  const drag = useRef<number | null>(null);
  const onDown = (e: React.PointerEvent) => {
    drag.current = e.clientY;
    (e.target as Element).setPointerCapture?.(e.pointerId);
    if (panel.current) panel.current.style.transition = "none";
  };
  const onMove = (e: React.PointerEvent) => {
    if (drag.current === null || !panel.current) return;
    panel.current.style.transform = `translateY(${Math.max(0, e.clientY - drag.current)}px)`;
  };
  const onUp = (e: React.PointerEvent) => {
    if (drag.current === null || !panel.current) return;
    const moved = e.clientY - drag.current;
    drag.current = null;
    panel.current.style.transition = "";
    panel.current.style.transform = "";
    if (moved > 90) onClose();
  };

  if (!open) return null;
  return (
    <div className="phone-sheet-layer">
      <button type="button" className="phone-scrim" aria-label="Close" onClick={onClose} />
      <div
        ref={panel}
        className={`phone-sheet${tall ? " tall" : ""}`}
        role="dialog"
        aria-modal="true"
        aria-label={label}
        tabIndex={-1}
      >
        <div className="phone-grab" onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerCancel={onUp} />
        <div className="phone-sheet-body">{children}</div>
      </div>
    </div>
  );
}
