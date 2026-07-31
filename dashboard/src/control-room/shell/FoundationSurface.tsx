export interface FoundationLine {
  label: string;
  detail: string;
}

export default function FoundationSurface({
  stage,
  title,
  summary,
  lines,
}: {
  stage: string;
  title: string;
  summary: string;
  lines: FoundationLine[];
}) {
  return (
    <section className="foundation-surface">
      <div className="foundation-status">
        <span className="led info" aria-hidden="true"></span>
        <span>READ-ONLY FOUNDATION · DATA BINDING IN STAGE {stage}</span>
      </div>
      <h3>{title}</h3>
      <p>{summary}</p>
      <dl>
        {lines.map((line) => (
          <div key={line.label}>
            <dt>{line.label}</dt>
            <dd>{line.detail}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
