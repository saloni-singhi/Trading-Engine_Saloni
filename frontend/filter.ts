export function filterRows<T extends { symbol: string; market: string }>(
  rows: T[],
  market: string,
  query: string,
) {
  return rows.filter(
    (r) =>
      (market === "All" || market === r.market) &&
      r.symbol.includes(query.trim().toUpperCase()),
  );
}
