/** What the analytics API's `alpha_pct` is called on screen.
 *
 *  The field is the desk's return minus the return a benchmark position of the
 *  same beta would have earned (Jensen's alpha). At a beta of 1 that is exactly
 *  the plain difference between the desk's return and the benchmark's, which is
 *  what it is almost everywhere here. So it reads "Return vs benchmark", and
 *  says "beta-adjusted" when the beta moves it off the plain difference. The
 *  word "alpha" is left to the API field name. */
export function vsBenchmarkLabel(
  metrics: { beta?: number | null } | null | undefined,
  style: "sentence" | "title" = "sentence",
): string {
  const beta = metrics?.beta;
  const adjusted = typeof beta === "number" && Number.isFinite(beta) && beta !== 0 && Math.abs(beta - 1) >= 0.005;
  if (style === "title") return adjusted ? "Return Vs Benchmark, Beta-Adjusted" : "Return Vs Benchmark";
  return adjusted ? "Return vs benchmark, beta-adjusted" : "Return vs benchmark";
}
