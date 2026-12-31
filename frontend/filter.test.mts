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
