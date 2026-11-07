// Dates and wording shared by the desk tabs and windows.
export function signedPct(value: number): string {
  return `${value < 0 ? "–" : "+"}${Math.abs(value).toFixed(1)}%`;
}

export function shortDate(value: string | null | undefined): string {
  if (!value) return "";
  const d = new Date(value.length <= 10 ? `${value}T12:00:00` : value.replace(" ", "T"));
  if (!Number.isFinite(d.getTime())) return value;
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

export function clock(value: string | null | undefined): string {
  if (!value || value.length <= 10) return "";
  const d = new Date(value.replace(" ", "T"));
  if (!Number.isFinite(d.getTime())) return "";
  return d.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
}

export function dateTime(value: string | null | undefined): string {
  const c = clock(value);
  return c ? `${shortDate(value)}, ${c}` : shortDate(value);
}

export function titleWords(value: string | null | undefined): string {
  return (value ?? "")
    .replace(/_/g, " ")
    .toLowerCase()
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

/** Dashes and minus signs in server text read as a real minus. */
export function cleanMoneyText(text: string): string {
  return text.replace(/\$-/g, "−$").replace(/\(-/g, "(−");
}
