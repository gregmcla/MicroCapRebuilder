// Shows toasts in the new view. Classic has no mounted Toaster, so failed actions there are silent;
// here a failed Update, Scan or Analyze always says so.
import { useEffect } from "react";
import { useToastStore } from "../../lib/toastStore";

export default function WorldToasts() {
  const toasts = useToastStore((s) => s.toasts);
  const dismiss = useToastStore((s) => s.dismiss);
  useEffect(() => {
    const timers = toasts.filter((t) => t.duration > 0).map((t) => setTimeout(() => dismiss(t.id), t.duration));
    return () => timers.forEach(clearTimeout);
  }, [toasts, dismiss]);
  if (!toasts.length) return null;
  return (
    <div className="lm-toasts" aria-live="polite">
      {toasts.slice(-3).map((t) => (
        <div key={t.id} className={`lm-toast ${t.kind}`} role={t.kind === "error" ? "alert" : "status"}>
          <b>{t.title}</b>
          {t.detail ? <span>{t.detail}</span> : null}
        </div>
      ))}
    </div>
  );
}
