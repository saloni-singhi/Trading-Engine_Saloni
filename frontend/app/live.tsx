import { useState } from "react";
import { Chart, clock, fmt, type Bar } from "./chart";
import { ranked, type Filters, type Candidate } from "../filter";

type Signal = Candidate & {
  id: string;
  reason?: string;
  venue: string;
  market: string;
  time: number;
  created: number;
  status: string;
  entry: number;
  zone: number[];
  stop: number;
  trailing: number;
  targets: number[];
  points: Record<string, number>;
  condition: string;
  rationale: string;
  invalidation: string;
  rr: number;
  holding: number;
  expires: number;
  cost: number;
};
type Quote = {
  price: number;
  bid: number;
  ask: number;
  spread: number;
  volume: number;
  depth: number;
  turnover: number;
  interest: number | null;
  funding: number | null;
  stamp: number;
};
type Instrument = {
  transport: string;
  symbol: string;
  quote: Quote | null;
  charts: Record<string, Bar[]>;
  signals: Signal[];
  status: string;
};
export type Feed = {
  transport: string;
  venue: string | null;
  market: string;
  lastUpdate: number | null;
  now: number;
  rows: Instrument[];
  connection: string;
  scanned: number;
  recent: Signal[];
};
const blank: Filters = {
  query: "",
  style: "",
  strategy: "",
  direction: "",
  quality: 0,
};
const intervals: Record<string, string> = {
  Scalping: "1m",
  Intraday: "5m",
  Swing: "1h",
};
const strategies = [
  "EMA pullback",
  "VWAP retest",
  "Volume breakout",
  "Breakout retest",
  "RSI momentum",
];
function Details({
  r,
  s,
  style,
  now,
}: {
  r: Instrument;
  s?: Signal;
  style: string;
  now: number;
}) {
  const q = r.quote;
  const levels: [string, number, string][] = s
    ? [
        ["Entry", s.entry, "#9acaff"],
        ["SL", s.stop, "#ff887e"],
        ...s.targets.map((v, i): [string, number, string] => [
          "T" + (i + 1),
          v,
          "#56dfb1",
        ]),
      ]
    : [];
  if (s && s.trailing !== s.stop) levels.push(["Trail", s.trailing, "#edbf70"]);
  return (
    <aside>
      <div className="flex justify-between">
        <h2>
          {r.symbol} · {intervals[style]}
        </h2>
        <strong>{fmt(q?.price)}</strong>
      </div>
      <small>
        {q
          ? clock(q.stamp) +
            " UTC · " +
            Math.max(0, Math.floor(now - q.stamp)) +
            "s old"
          : "Quote unavailable"}{" "}
        · {r.transport} · {r.status}
      </small>
      <Chart
        bars={r.charts[style] ?? []}
        levels={levels}
        interval={intervals[style]}
      />
      {q && (
        <p>
          Bid {fmt(q.bid)} · Ask {fmt(q.ask)} · {(100 * q.spread).toFixed(3)}%
          spread
          <small>
            24h volume {fmt(q.volume)} · Turnover {fmt(q.turnover)} · Smaller
            top level {fmt(q.depth)} in quote currency
          </small>
          {q.interest != null && <small>Open interest {fmt(q.interest)}</small>}
          {q.funding != null && <small>Funding {fmt(q.funding * 100)}%</small>}
        </p>
      )}
      {!s ? (
        <p>No qualifying setup for this selection.</p>
      ) : (
        <>
          <hr />
          <h2 className={s.direction === "LONG" ? "up" : "down"}>
            {s.direction} · {s.strategy}
          </h2>
          <p>
            {s.style} · {s.status} · {s.score}/100
          </p>
          <small>
            Signal candle {clock(s.time)} UTC · Observed {clock(s.created)} UTC
          </small>
          <p>
            Entry zone {s.zone.map(fmt).join(" – ")}
            <br />
            {s.condition}
          </p>
          <div className="grid grid-cols-2 gap-4">
            {Object.entries({
              Entry: s.entry,
              Stop: s.stop,
              "Target 1": s.targets[0],
              "Target 2": s.targets[1],
              "Target 3": s.targets[2],
              Trail: s.trailing,
              "Net R at T3": s.rr,
              "Cost per unit": s.cost,
            }).map(([k, v]) => (
              <div key={k}>
                <small>{k}</small>
                <strong>{fmt(v)}</strong>
              </div>
            ))}
          </div>
          <p>{s.rationale}</p>
          {Object.entries(s.points).map(([k, n]) => (
            <div key={k} className="flex justify-between">
              <span>{k}</span>
              <b>+{n}</b>
            </div>
          ))}
          <p>
            Holding window up to{" "}
            {s.holding < 3600
              ? s.holding / 60 + " min"
              : s.holding / 3600 + " hours"}{" "}
            · Expires {clock(s.expires)} UTC
          </p>
          <small>
            {s.invalidation} Scores are rule points. No fill or profit is
            implied.
          </small>
        </>
      )}
    </aside>
  );
}

export function Live({ data: d }: { data: Feed }) {
  const [f, set] = useState(blank),
    [selection, pick] = useState(""),
    [history, show] = useState(false);
  const signals = ranked(
    d.rows.flatMap((r) => r.signals),
    f,
  );
  const bySymbol = new Map(d.rows.map((r) => [r.symbol, r]));
  const items: { r: Instrument; s?: Signal; key: string }[] = signals.map(
    (s) => ({ s, r: bySymbol.get(s.symbol)!, key: s.id }),
  );
  if (!f.strategy && !f.direction && !f.quality)
    for (const r of d.rows) {
      if (
        !signals.some((s) => s.symbol === r.symbol) &&
        r.symbol.includes(f.query.trim().toUpperCase())
      )
        items.push({ r, key: r.symbol });
    }
  const active = items.find((i) => i.key === selection) ?? items[0];
  const online =
    !!d.lastUpdate && d.now - d.lastUpdate < 15 && d.rows.some((r) => r.quote);
  return (
    <main>
      <header className="flex items-center justify-between flex-wrap gap-3">
        <b className="text-xl">
          <i>◢</i> Meridian
        </b>
        <label>
          {online
            ? "LIVE · " + d.transport
            : d.transport === "STALE"
              ? "STALE"
              : "OFFLINE"}{" "}
          / PAPER ONLY
        </label>
        <small>
          {d.venue?.toUpperCase()} · {d.market} · {d.connection}
        </small>
      </header>
      <h1>Crypto scanner</h1>
      <p>
        {d.scanned} scanning · {d.rows.length} monitored ·{" "}
        {signals.filter((s) => s.direction === "LONG").length} long ·{" "}
        {signals.filter((s) => s.direction === "SHORT").length} short
        <small>
          Last market update{" "}
          {d.lastUpdate ? clock(d.lastUpdate) + " UTC" : "unavailable"} ·{" "}
          {d.venue === "kraken" ? "USD" : "USDT"} ·{" "}
          {d.rows.filter((r) => r.transport === "STREAMING").length} streaming ·{" "}
          {d.rows.filter((r) => r.transport === "POLLING").length} polling. REST
          samples may miss price crossings.
        </small>
      </p>
      <nav className="flex gap-2 flex-wrap my-6">
        {(
          [
            ["style", Object.keys(intervals)],
            ["strategy", strategies],
            ["direction", ["LONG", "SHORT"]],
          ] as [keyof Filters, string[]][]
        ).map(([k, values]) => (
          <select
            key={k}
            aria-label={k}
            value={f[k]}
            onChange={(e) => set({ ...f, [k]: e.target.value })}
          >
            <option value="">Any {k}</option>
            {values.map((v) => (
              <option key={v}>{v}</option>
            ))}
          </select>
        ))}
        <select
          aria-label="Minimum quality"
          value={f.quality}
          onChange={(e) => set({ ...f, quality: +e.target.value })}
        >
          {[0, 60, 70, 80, 90, 100].map((n) => (
            <option value={n} key={n}>
              {n ? "Score ≥ " + n : "Any score"}
            </option>
          ))}
        </select>
        <button aria-pressed={history} onClick={() => show(!history)}>
          History
        </button>
        <input
          aria-label="Search symbols"
          placeholder="Search symbols"
          value={f.query}
          onChange={(e) => set({ ...f, query: e.target.value })}
        />
      </nav>
      {history && (
        <article className="p-4 mb-4">
          <h2>Recent signals · all exchanges</h2>
          {!d.recent.length && <p>No saved signals.</p>}
          {d.recent.map((s) => (
            <p key={s.id}>
              {clock(s.time)} UTC · {s.venue} {s.market} · {s.symbol}{" "}
              {s.direction} · {s.style} · {s.strategy} · {s.status} {s.reason}
            </p>
          ))}
        </article>
      )}
      <section>
        <article>
          <div className="line titles">
            <span>Instrument</span>
            <span>Price</span>
            <span>Setup</span>
            <span>Score</span>
          </div>
          {items.map(({ r, s, key }) => (
            <button
              key={key}
              className="line"
              aria-pressed={active?.key === key}
              onClick={() => pick(key)}
            >
              <b>
                {r.symbol}
                <small>
                  {s?.style ?? f.style} {s?.strategy}
                </small>
              </b>
              <span>{fmt(r.quote?.price)}</span>
              <span
                className={s?.direction === "LONG" ? "up" : s ? "down" : ""}
              >
                {s?.direction ?? "—"}
                <small>{s?.status ?? r.status}</small>
              </span>
              <b>{s?.score ?? "—"}</b>
            </button>
          ))}
          {!items.length && (
            <p className="p-6">
              {online
                ? "No matching opportunities"
                : "Waiting for fresh exchange data. No simulated prices."}
            </p>
          )}
        </article>
        {active && (
          <Details
            r={active.r}
            s={active.s}
            style={active.s?.style || f.style || "Scalping"}
            now={d.now}
          />
        )}
      </section>
    </main>
  );
}
