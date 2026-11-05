import { useEffect, useRef, type ReactNode } from "react";
import { play } from "../../lib/sounds";
import { PHONE_QUERY, useIsPhone } from "../phone/useIsPhone";
import { escapeCloses } from "./escapeCloses";

export default function ContextDrawer({
  eyebrow,
  title,
  backHref,
  meta,
  children,
  wide = false,
  className = "",
}: {
  eyebrow: string;
  title: string;
  backHref: string;
  meta?: string;
  children: ReactNode;
  wide?: boolean;
  className?: string;
}) {
  const closeRef = useRef<HTMLAnchorElement>(null);
  const phone = useIsPhone();

  useEffect(() => {
    // On desktop this is page content; only the phone's sheet opens as an event.
    if (window.matchMedia?.(PHONE_QUERY).matches) play("drawerOpen");
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const focusFrame = requestAnimationFrame(() => closeRef.current?.focus());
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      if (!escapeCloses({ phone: !!window.matchMedia?.(PHONE_QUERY).matches, closeVisible: closeRef.current?.offsetParent != null })) return;
      event.preventDefault();
      play("drawerClose");
      window.location.hash = backHref.startsWith("#") ? backHref.slice(1) : backHref;
    };
    document.addEventListener("keydown", onKey);
    return () => {
      cancelAnimationFrame(focusFrame);
      document.removeEventListener("keydown", onKey);
      if (previous?.isConnected) previous.focus();
    };
  }, [backHref]);

  return (
    <aside
      className={`contextdrawer${wide ? " wide" : ""}${className ? ` ${className}` : ""}`}
      role={phone ? "dialog" : undefined}
      aria-modal={phone ? "false" : undefined}
      aria-label={title}
    >
      <header className="contextdrawer-head">
        <div>
          <span className="microlabel">{eyebrow}</span>
          <h2>{title}</h2>
        </div>
        {meta ? <span className="contextdrawer-meta mono">{meta}</span> : null}
        <a
          ref={closeRef}
          className="contextdrawer-close"
          href={backHref}
          aria-label={`Close ${title}`}
          onClick={() => play("drawerClose")}
        >
          Close <span aria-hidden="true">×</span>
        </a>
      </header>
      <div className="contextdrawer-body">{children}</div>
    </aside>
  );
}
