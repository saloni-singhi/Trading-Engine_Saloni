import test from "node:test";
import assert from "node:assert/strict";
import { filterRows } from "./filter.ts";
test("combines market and symbol filters", () => {
  const rows = [
    { symbol: "BTCUSDT", market: "Crypto" },
    { symbol: "GOLD MINI", market: "MCX" },
  ];
  assert.deepEqual(filterRows(rows, "All", " btc "), [rows[0]]);
  assert.deepEqual(filterRows(rows, "MCX", "btc"), []);
});

import { ranked } from "./filter.ts";
const base = {
  symbol: "BTCUSDT",
  style: "Swing",
  strategy: "VWAP retest",
  direction: "SHORT",
  score: 88,
};
const blank = { query: "", style: "", strategy: "", direction: "", quality: 0 };
test("orders by quality without mutating the source", () => {
  const input = [base, { ...base, score: 92 }];
  assert.deepEqual(
    ranked(input, blank).map((s) => s.score),
    [92, 88],
  );
  assert.equal(input[0].score, 88);
});
test("combines symbol, style, strategy, direction and score filters", () => {
  const input = [
    base,
    { ...base, symbol: "ETHUSDT" },
    { ...base, style: "Intraday" },
    { ...base, strategy: "EMA pullback" },
    { ...base, direction: "LONG" },
    { ...base, score: 70 },
  ];
  assert.deepEqual(
    ranked(input, {
      query: " btc ",
      style: "Swing",
      strategy: "VWAP retest",
      direction: "SHORT",
      quality: 80,
    }),
    [base],
  );
});
