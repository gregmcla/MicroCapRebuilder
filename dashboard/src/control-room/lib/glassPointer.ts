/** Lit-glass surfaces: a light that follows the cursor across a card and an
 * optional tilt toward it. Pointer position is written straight to CSS
 * variables (--mx, --my, --rx, --ry), so the motion never re-renders React.
 * Only a mouse drives it: touch and pen leave the card at rest, so a tap or a
 * scroll on a phone never tilts a card. */
import type { PointerEvent } from "react";

export function glassPointer(tilt = 0) {
  return {
    onPointerMove(event: PointerEvent<HTMLElement>) {
      if (event.pointerType !== "mouse") return;
      const card = event.currentTarget;
      const box = card.getBoundingClientRect();
      const px = (event.clientX - box.left) / box.width,
        py = (event.clientY - box.top) / box.height;
      card.style.setProperty("--mx", `${(px * 100).toFixed(1)}%`);
      card.style.setProperty("--my", `${(py * 100).toFixed(1)}%`);
      if (tilt) {
        card.style.setProperty("--ry", `${((px - 0.5) * tilt).toFixed(2)}deg`);
        card.style.setProperty("--rx", `${((0.5 - py) * tilt * 0.85).toFixed(2)}deg`);
      }
    },
    onPointerLeave(event: PointerEvent<HTMLElement>) {
      if (event.pointerType !== "mouse") return;
      event.currentTarget.style.setProperty("--rx", "0deg");
      event.currentTarget.style.setProperty("--ry", "0deg");
    },
  };
}
