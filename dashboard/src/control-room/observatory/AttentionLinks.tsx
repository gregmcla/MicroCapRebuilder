import type { AttentionBeat } from "./attentionModel";
export interface AttentionAnchor {
  ticker: string;
  x: number;
  y: number;
  side: "market" | "book";
}
function attentionPath(
  cx: number,
  cy: number,
  radius: number,
  point: AttentionAnchor,
  bend = 0,
) {
  const side = point.x < cx ? -1 : 1;
  const x = cx + side * radius * 0.8;
  const y = cy + (point.y - cy) * 0.12;
  return `M${x},${y} C${cx + side * radius * 1.55},${y + bend} ${point.x - side * 75},${point.y + bend} ${point.x},${point.y}`;
}
export default function AttentionLinks({
  pid,
  beat,
  recent,
  anchors,
  cx,
  cy,
  radius,
}: {
  pid: string;
  beat: AttentionBeat | null;
  recent: AttentionBeat[];
  anchors: AttentionAnchor[];
  cx: number;
  cy: number;
  radius: number;
}) {
  const now = new Set(beat?.tickers.slice(0, 6));
  return (
    <g className="df-attention-links">
      {recent
        .slice(-3)
        .map((old, i) =>
          anchors
            .filter((a) => old.tickers.includes(a.ticker) && !now.has(a.ticker))
            .map((a) => (
              <path
                key={`${pid}:${old.id}:${a.side}:${a.ticker}:memory`}
                d={attentionPath(cx, cy, radius, a)}
                className="df-attention-afterimage"
                opacity={(i + 1) * 0.09}
              />
            )),
        )}
      {anchors
        .filter((a) => now.has(a.ticker))
        .map((a) => {
          const d = attentionPath(cx, cy, radius, a);
          const side = a.x < cx ? -1 : 1;
          return (
            <g
              key={`${pid}:${a.side}:${a.ticker}:${beat?.id}`}
              className={`df-attention-connection ${a.side}`}
            >
              <path d={d} className="df-ribbon-aura" />
              <path d={d} className="df-ribbon-body" pathLength="1" />
              {[-7, 7].map((bend) => (
                <path
                  key={bend}
                  d={attentionPath(cx, cy, radius, a, bend)}
                  className="df-ribbon-filament"
                  pathLength="1"
                />
              ))}
              <path d={d} className="df-ribbon-front" pathLength="1" />
              <path d={d} className="df-ribbon-return" pathLength="1" />
              <circle
                cx={cx + side * radius * 0.8}
                cy={cy + (a.y - cy) * 0.12}
                r="5"
                className="df-attachment"
              />
              <circle cx={a.x} cy={a.y} r="16" className="df-mention-ring" />
              <circle cx={a.x} cy={a.y} r="28" className="df-mention-wave" />
            </g>
          );
        })}
    </g>
  );
}
