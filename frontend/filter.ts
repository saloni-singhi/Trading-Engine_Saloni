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

export type Filters = {
  query: string;
  style: string;
  strategy: string;
  direction: string;
  quality: number;
};
export type Candidate = {
  symbol: string;
  style: string;
  strategy: string;
  direction: string;
  score: number;
};
export function ranked<T extends Candidate>(items: T[], filters: Filters) {
  return items
    .filter(
      (item) =>
        item.symbol.includes(filters.query.trim().toUpperCase()) &&
        (!filters.style || filters.style === item.style) &&
        (!filters.strategy || filters.strategy === item.strategy) &&
        (!filters.direction || filters.direction === item.direction) &&
        item.score >= filters.quality,
    )
    .sort((a, b) => b.score - a.score);
}
