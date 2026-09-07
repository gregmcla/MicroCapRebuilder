/** A failed PM call is not a successful hold decision, even with zero actions. */
import "./analysis-fallback.css";
export default function AnalysisFallbackNotice({
  reason,
  hasProposals,
}: {
  reason?: string;
  hasProposals: boolean;
}) {
  return (
    <div className="statebanner warned df-fallback-notice" role="alert">
      <b>PM analysis unavailable — fallback result</b>
      <p>
        The PM did not produce a valid plan.{" "}
        {hasProposals
          ? "Only the existing protective-sell fallback produced proposals; review them individually."
          : "The protective-sell fallback produced no proposals. This is not a PM decision to hold."}
      </p>
      <p>
        {reason ||
          "The recorded provider failure reason is being retrieved from this run’s trace."}
      </p>
    </div>
  );
}
