import { useState } from "react";
export const fmt = (v?: number | null) =>
  v?.toLocaleString("en-US", { maximumSignificantDigits: 8 }) ?? "—";
export const clock = (t: number) =>
  new Date(t * 1000).toISOString().slice(0, 19).replace("T", " ");
export type Bar = {
  open: number;
  high: number;
  low: number;
  close: number;
  end: number;
};
export function Chart({
  bars,
  levels = [],
  interval = "1m",
}: {
  bars: Bar[];
  levels?: [string, number, string][];
  interval?: string;
}) {
  const [index, hover] = useState(-1);
  if (!bars.length) return <p>Awaiting first close</p>;
  const lo = Math.min(...levels.map((l) => l[1]), ...bars.map((b) => b.low)),
    hi = Math.max(...levels.map((l) => l[1]), ...bars.map((b) => b.high));
  const y = (v: number) => 165 - (155 * (v - lo)) / (hi - lo || 1);
  const bar = bars[index] ?? bars[bars.length - 1];
  return (
    <>
      <svg
        viewBox="0 0 480 180"
        onMouseLeave={() => hover(-1)}
        aria-label={interval + " candles"}
      >
        {[10, 61, 113, 165].map((h) => (
          <path key={h} d={"M0 " + h + "H480"} stroke="#29333f" />
        ))}
        {bars.map((b, i) => (
          <g
            key={b.end}
            transform={"translate(" + (i * 10 + 5) + " 0)"}
            fill={b.close >= b.open ? "#56dfb1" : "#ff887e"}
            onMouseEnter={() => hover(i)}
          >
            <rect
              x="-5"
              width="10"
              height="180"
              fill={index === i ? "#ffffff18" : "transparent"}
            />
            <rect
              x="-0.6"
              width="1.2"
              y={y(b.high)}
              height={y(b.low) - y(b.high)}
            />
            <rect
              x="-3"
              width="6"
              y={y(Math.max(b.open, b.close))}
              height={Math.max(1, Math.abs(y(b.open) - y(b.close)))}
            />
          </g>
        ))}
        {levels.map(([label, value, color]) => (
          <g key={label} pointerEvents="none">
            <path
              d={"M0 " + y(value) + "H480"}
              stroke={color}
              strokeDasharray="5 3"
            />
            <text
              x="4"
              y={y(value) - 2}
              fill={color}
              fontSize="11"
              stroke="#131b25"
              strokeWidth="3"
              paintOrder="stroke"
            >
              {label} {fmt(value)}
            </text>
          </g>
        ))}
      </svg>
      <small>
        {clock(bar.end)} UTC · O {fmt(bar.open)} H {fmt(bar.high)} L{" "}
        {fmt(bar.low)} C {fmt(bar.close)}
      </small>
    </>
  );
}
