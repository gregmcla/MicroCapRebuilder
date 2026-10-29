/** Sideways swipe between places on the phone strip. The page follows the finger;
 *  past a quarter of the screen (or a quick flick) it commits to the next place.
 *  Gestures that start on a chart, sheet, form field or sideways-scrolling table
 *  belong to that element and never move the strip. */

import { useEffect, type RefObject } from "react";

export type Axis = "x" | "y";

export function axisOf(dx: number, dy: number): Axis | null {
  if (Math.abs(dx) < 10 && Math.abs(dy) < 10) return null;
  return Math.abs(dx) > Math.abs(dy) * 1.2 ? "x" : "y";
}

export function swipeDecision(s: {
  dx: number;
  dy: number;
  width: number;
  vx: number;
  startedInNoSwipe: boolean;
}): -1 | 0 | 1 {
  if (s.startedInNoSwipe || axisOf(s.dx, s.dy) !== "x") return 0;
  const far = Math.abs(s.dx) > s.width * 0.25;
  const fast = Math.abs(s.vx) > 0.5 && Math.sign(s.vx) === Math.sign(s.dx);
  if (!far && !fast) return 0;
  return s.dx < 0 ? 1 : -1;
}

const NO_SWIPE = "[data-no-swipe], .phone-sheet, .contextdrawer, input, textarea, select";

function startsInNoSwipe(target: EventTarget | null, host: HTMLElement): boolean {
  if (!(target instanceof Element)) return false;
  if (target.closest(NO_SWIPE)) return true;
  for (let el: Element | null = target; el && el !== host; el = el.parentElement) {
    if (el.scrollWidth > el.clientWidth + 1 && getComputedStyle(el).overflowX !== "visible") return true;
  }
  return false;
}

/** Follows the finger on `ref`, rubber-banding where `canGo` says there is no
 *  place, and calls `onCommit` with the direction once a swipe commits. */
export function useStripSwipe(
  ref: RefObject<HTMLElement | null>,
  canGo: (dir: -1 | 1) => boolean,
  onCommit: (dir: -1 | 1) => void,
): void {
  useEffect(() => {
    const host = ref.current;
    if (!host) return;
    let start: { x: number; y: number; t: number; blocked: boolean } | null = null;
    let axis: Axis | null = null;
    let last = { x: 0, t: 0, vx: 0 };

    const settle = (px: number, animate: boolean) => {
      host.style.transition = animate ? "transform 220ms cubic-bezier(.2,.8,.2,1)" : "none";
      host.style.transform = px ? `translateX(${px}px)` : "";
    };
    const down = (e: PointerEvent) => {
      if (e.pointerType === "mouse" && e.button !== 0) return;
      start = { x: e.clientX, y: e.clientY, t: e.timeStamp, blocked: startsInNoSwipe(e.target, host) };
      axis = null;
      last = { x: e.clientX, t: e.timeStamp, vx: 0 };
    };
    const move = (e: PointerEvent) => {
      if (!start || start.blocked) return;
      const dx = e.clientX - start.x;
      axis ??= axisOf(dx, e.clientY - start.y);
      if (axis !== "x") return;
      const dt = e.timeStamp - last.t;
      if (dt > 0) last = { x: e.clientX, t: e.timeStamp, vx: (e.clientX - last.x) / dt };
      const dir: -1 | 1 = dx < 0 ? 1 : -1;
      settle(canGo(dir) ? dx : dx / 3, false);
    };
    const up = (e: PointerEvent) => {
      if (!start) return;
      const dir = swipeDecision({
        dx: e.clientX - start.x,
        dy: e.clientY - start.y,
        width: host.clientWidth,
        vx: last.vx,
        startedInNoSwipe: start.blocked,
      });
      start = null;
      if (dir !== 0 && canGo(dir)) {
        settle(-dir * host.clientWidth, true);
        window.setTimeout(() => {
          settle(0, false);
          onCommit(dir);
        }, 200);
      } else {
        settle(0, true);
      }
    };
    // A swipe that moved the strip must not also click what it started on.
    const click = (e: MouseEvent) => {
      if (axis === "x") {
        e.stopPropagation();
        e.preventDefault();
        axis = null;
      }
    };
    host.addEventListener("pointerdown", down);
    host.addEventListener("pointermove", move);
    host.addEventListener("pointerup", up);
    host.addEventListener("pointercancel", up);
    host.addEventListener("click", click, true);
    return () => {
      host.removeEventListener("pointerdown", down);
      host.removeEventListener("pointermove", move);
      host.removeEventListener("pointerup", up);
      host.removeEventListener("pointercancel", up);
      host.removeEventListener("click", click, true);
    };
  }, [ref, canGo, onCommit]);
}
