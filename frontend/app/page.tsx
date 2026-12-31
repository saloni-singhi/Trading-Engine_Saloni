"use client";
import { useState, useEffect } from "react";
import { filterRows } from "../filter";

import { Chart, type Bar } from "./chart";
import { Live, type Feed } from "./live";
type Row = {
  symbol: string;
  market: string;
  candles: Bar[];
  score: number | null;
  status: string;
  direction?: string;
  strategy?: string;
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

function Detail({ row: r }: { row: Row }) {
  const t = r.trade;
  return (
    <aside>
      <div className="flex justify-between">
        <h2>{r.symbol}</h2>
        <span>{r.market} · 1m</span>
      </div>
      <Chart bars={r.candles} />
      <hr />
      <h2>
        {r.direction} {r.strategy} · {r.status}
      </h2>
      <p>
        RSI {fmt(r.rsi)}　 ATR {fmt(r.atr)}
      </p>
      {r.checks && (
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
        Research score only. No calibrated probabilities, ML, derivatives, SMC
        or higher timeframe checks. Stops cannot guarantee a loss limit.
      </small>
    </aside>
  );
}

export default function Page() {
  const [data, set] = useState<Data>(),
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
  if (data?.feed === "live") return <Live data={data as unknown as Feed} />;
  const rows = filterRows(data?.rows ?? [], market, query);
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
        {["All", "Crypto", "Index", "MCX"].map((m) => (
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
      <section>
        <article>
          <div className="line titles">
            <span>Instrument</span>
            <span>Close</span>
            <span>Setup</span>
            <span>Score</span>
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
              <span>{fmt(r.candles.at(-1)?.close)}</span>
              <span
                className={
                  r.direction === "Long" ? "up" : r.direction ? "down" : ""
                }
              >
                {r.direction ?? "—"} {r.strategy}
                <small>{r.status}</small>
              </span>
              <b>{r.score ?? "—"}</b>
            </button>
          ))}
          {!rows.length && (
            <p className="p-6">
              {data ? "No matches" : "Waiting for scanner…"}
            </p>
          )}
        </article>
        {active && <Detail row={active} />}
      </section>
    </main>
  );
}
