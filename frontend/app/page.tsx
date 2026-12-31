"use client";
import { useState, useEffect } from "react";
import { filterRows } from "../filter";

type Bar = {
  open: number;
  high: number;
  low: number;
  close: number;
  end: number;
};
type Row = {
  symbol: string;
  market: string;
  filter?: string;
  modes?: Record<string, string>;
  expiry?: string;
  quote?: { price: number; timestamp: number };
  candles: Bar[];
  score: number | null;
  status: string;
  direction?: string;
  strategy?: string;
  frames?: Record<string, { trend: string; rsi: number; end: number }>;
  rsi?: number;
  atr?: number;
  checks?: Record<string, boolean>;
  trade?: {
    entry: number;
    stop: number;
    targets: number[];
    rr: number;
    trail: number;
    quantity: number;
    costs: number;
    loss: number;
  };
};
type Data = { feed: string; connection: string; now: number; rows: Row[] };
const fmt = (v?: number) =>
  v?.toLocaleString("en-US", { maximumFractionDigits: 3 }) ?? "—";
const clock = (t: number) => new Date(t * 1000).toISOString().slice(11, 19);

function Chart({ bars }: { bars: Bar[] }) {
  const [index, hover] = useState(-1);
  if (!bars.length) return <p>Awaiting first close</p>;
  const lo = Math.min(...bars.map((b) => b.low)),
    hi = Math.max(...bars.map((b) => b.high));
  const y = (v: number) => 165 - (155 * (v - lo)) / (hi - lo || 1);
  const bar = bars[index] ?? bars[bars.length - 1];
  return (
    <>
      <svg
        viewBox="0 0 480 180"
        onMouseLeave={() => hover(-1)}
        aria-label="One minute candles"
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
      </svg>
      <small>
        {clock(bar.end)} UTC · O {fmt(bar.open)} H {fmt(bar.high)} L{" "}
        {fmt(bar.low)} C {fmt(bar.close)}
      </small>
    </>
  );
}

function Detail({ row: r, view }: { row: Row; view: string }) {
  const intervals: Record<string, string[]> = {
    Scalping: ["1m", "5m", "15m"],
    Intraday: ["5m", "15m", "30m", "1h"],
    Swing: ["1h", "4h", "1d", "1w"],
  };
  const t = view === "Scalping" ? r.trade : undefined;
  return (
    <aside>
      <div className="flex justify-between">
        <h2>{r.symbol}</h2>
        <span>{r.market} · 1m</span>
      </div>
      {r.expiry && (
        <p>
          Expiry {r.expiry} ·{" "}
          {r.quote
            ? "LTP ₹" +
              fmt(r.quote.price) +
              " at " +
              clock(r.quote.timestamp / 1000) +
              " UTC"
            : "No fresh quote"}
          {r.candles.length > 0 && (
            <small>
              Last close {new Date(r.candles.at(-1)!.end * 1000).toISOString()}
            </small>
          )}
        </p>
      )}
      <Chart bars={r.candles} />
      <hr />
      <h2>
        {view === "Scalping"
          ? [r.direction, r.strategy, r.status].filter(Boolean).join(" · ")
          : view + " trend · " + (r.modes?.[view] ?? "Incomplete")}
      </h2>
      <p>Session & volume · {r.filter ?? "Unavailable"}</p>
      {view !== "Scalping" && (
        <small>Trend research only. Chart above shows one-minute closes.</small>
      )}
      <div
        className="grid grid-cols-3 gap-2 my-4"
        aria-label="Closed candle trends"
      >
        {intervals[view].map((interval) => {
          const frame = r.frames?.[interval];
          return (
            <div key={interval}>
              <b>
                {interval} · {frame?.trend ?? "—"}
              </b>
              {frame ? (
                <>
                  <small>RSI {fmt(frame.rsi)}</small>
                  <small>
                    {new Date(frame.end * 1000)
                      .toISOString()
                      .slice(0, 16)
                      .replace("T", " ")}{" "}
                    UTC
                  </small>
                </>
              ) : (
                <small>Unavailable</small>
              )}
            </div>
          );
        })}
      </div>
      {view === "Scalping" && r.checks && (
        <p>
          {Object.entries(r.checks).map(([k, v]) => (
            <span key={k} className={v ? "up" : ""}>
              {v ? "✓" : "×"} {k}　
            </span>
          ))}
        </p>
      )}
      {t && (
        <>
          <div className="grid grid-cols-2 gap-4 my-5">
            {Object.entries({
              "Entry at close": t.entry,
              "Initial stop": t.stop,
              Units: t.quantity,
              "Net R at T3": t.rr,
              "Est. loss ₹": t.loss,
              "Costs ₹": t.costs,
            }).map(([k, v]) => (
              <div key={k}>
                <small>{k}</small>
                <strong>{fmt(v)}</strong>
              </div>
            ))}
          </div>
          <b>Targets　{t.targets.map((n) => fmt(n)).join(" / ")}</b>
          <p>
            Invalidate at stop. Trail by {fmt(t.trail)} from the best close
            without widening. Exit within 15 minutes. Management is manual.
          </p>
        </>
      )}
      <small>
        Research score only. No calibrated probabilities, ML, derivatives or
        SMC. Plans require matching 5m and 15m trends. Stops cannot guarantee a
        loss limit.
      </small>
    </aside>
  );
}

export default function Page() {
  const [data, set] = useState<Data>(),
    [view, setView] = useState("Scalping"),
    [passed, setPassed] = useState(false),
    [market, select] = useState("All"),
    [query, search] = useState(""),
    [symbol, pick] = useState("");
  useEffect(() => {
    let stopped = false,
      socket: WebSocket,
      retry: number,
      timeout: number;
    function connect() {
      socket = new WebSocket(
        process.env.NEXT_PUBLIC_STREAM_URL ||
          "ws://" + location.hostname + ":8000/stream",
      );
      socket.onmessage = (e) => {
        set(JSON.parse(e.data));
        clearTimeout(timeout);
        timeout = window.setTimeout(() => {
          set(undefined);
          socket.close();
        }, 9500);
      };
      socket.onclose = () => {
        clearTimeout(timeout);
        if (!stopped) {
          set(undefined);
          retry = window.setTimeout(connect, 2000);
        }
      };
    }
    connect();
    return () => {
      stopped = true;
      clearTimeout(timeout);
      clearTimeout(retry);
      socket.close();
    };
  }, []);
  const rows = filterRows(data?.rows ?? [], market, query).filter(
    (r) => !passed || r.filter === "Passed",
  );
  const active = rows.find((r) => r.symbol === symbol) ?? rows[0];
  return (
    <main>
      <header className="flex items-center justify-between flex-wrap gap-3">
        <b className="text-xl">
          <i>◢</i> Meridian
        </b>
        <label>{data?.feed.toUpperCase() ?? "OFFLINE"}　/　PAPER ONLY</label>
        <small>
          {data
            ? data.connection + " · " + clock(data.now) + " UTC"
            : "Connecting…"}
        </small>
      </header>
      <h1>Market scanner</h1>
      <p>
        {data?.feed === "demo"
          ? "Simulated prices and contract terms · INR risk model"
          : "Observations only · live eligibility checks unavailable"}{" "}
        · 1 minute closes
      </p>
      <nav className="flex gap-2 flex-wrap my-6">
        {(data?.feed === "angel"
          ? ["All", "NFO", "MCX"]
          : ["All", "Crypto", "Index", "MCX"]
        ).map((m) => (
          <button key={m} aria-pressed={market === m} onClick={() => select(m)}>
            {m}
          </button>
        ))}
        <input
          placeholder="Search symbols"
          aria-label="Search symbols"
          value={query}
          onChange={(e) => search(e.target.value)}
        />
      </nav>
      <nav className="flex gap-2 mb-4 flex-wrap" aria-label="Analysis horizon">
        {["Scalping", "Intraday", "Swing"].map((name) => (
          <button
            key={name}
            aria-pressed={view === name}
            onClick={() => setView(name)}
          >
            {name}
          </button>
        ))}
        <button
          className="ml-auto"
          aria-pressed={passed}
          onClick={() => setPassed(!passed)}
        >
          Session & volume passed only
        </button>
      </nav>
      <section>
        <article>
          <div className="line titles">
            <span>Instrument</span>
            <span>Close</span>
            <span>{view === "Scalping" ? "Setup" : view}</span>
            <span>{view === "Scalping" ? "Score" : "Trend"}</span>
          </div>
          {rows.map((r) => (
            <button
              className="line"
              key={r.symbol}
              aria-pressed={active === r}
              onClick={() => pick(r.symbol)}
            >
              <b>
                {r.symbol}
                <small>{r.market}</small>
              </b>
              <span>
                {fmt(r.candles.at(-1)?.close)}
                {r.expiry && <small>LTP {fmt(r.quote?.price)}</small>}
              </span>
              {view === "Scalping" ? (
                <>
                  <span
                    className={
                      r.direction === "Long" ? "up" : r.direction ? "down" : ""
                    }
                  >
                    {r.direction ?? "—"} {r.strategy}
                    <small>{r.status}</small>
                  </span>
                  <b>{r.score ?? "—"}</b>
                </>
              ) : (
                <>
                  <span>
                    {r.filter}
                    <small>{r.status}</small>
                  </span>
                  <b>{r.modes?.[view] ?? "—"}</b>
                </>
              )}
            </button>
          ))}
          {!rows.length && (
            <p className="p-6">
              {data ? "No matches" : "Waiting for scanner…"}
            </p>
          )}
        </article>
        {active && <Detail row={active} view={view} />}
      </section>
    </main>
  );
}
