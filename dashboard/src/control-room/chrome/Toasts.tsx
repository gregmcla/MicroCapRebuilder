// Shows toasts. The new view shows them all. Classic shows failed actions and warnings, so a failure says so;
// its screens already show their own successes and read errors.
import { useEffect } from "react";
import { toastsToShow, useToastStore, type Toast } from "../../lib/toastStore";

interface Props {
  /** Class prefix for the styles: `lm` in the new view, `cr` in Classic. */
  look: "lm" | "cr";
  only?: (t: Toast) => boolean;
}

export default function Toasts({ look, only }: Props) {
  const toasts = useToastStore((s) => s.toasts);
  const dismiss = useToastStore((s) => s.dismiss);
  // Every toast times out here, shown or not, so one held back can't linger in the store.
  useEffect(() => {
    const timers = toasts.filter((t) => t.duration > 0).map((t) => setTimeout(() => dismiss(t.id), t.duration));
    return () => timers.forEach(clearTimeout);
  }, [toasts, dismiss]);
  const shown = toastsToShow(toasts, only);
  if (!shown.length) return null;
  return (
    <div className={`${look}-toasts`} aria-live="polite">
      {shown.map((t) => (
        <div key={t.id} className={`${look}-toast ${t.kind}`} role={t.kind === "error" ? "alert" : "status"}>
          <b>{t.title}</b>
          {t.detail ? <span>{t.detail}</span> : null}
        </div>
      ))}
    </div>
  );
}
