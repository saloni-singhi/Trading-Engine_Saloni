"""Opt-in public API smoke test. Never replace a failed request with fixtures."""

import asyncio
import sys
import time

import httpx

from .markets import Exchange, RateLimited, Settings


async def probe(name, market):
    async with httpx.AsyncClient(timeout=12) as client:
        try:
            if name == "coindcx":
                for url in (
                    "https://api.coindcx.com/exchange/ticker",
                    "https://public.coindcx.com/market_data/candles?pair=B-BTC_USDT&interval=1m",
                ):
                    response = await client.get(url)
                    response.raise_for_status()
                    if not response.json():
                        raise ValueError("Empty response")
                print("coindcx: endpoints reachable; evaluation only")
                return True
            cfg = Settings(market=market)
            exchange = Exchange(name, cfg, client)
            first = await exchange.quotes()
            eligible = [q for q in first if q.eligible(time.time(), cfg)][:50]
            print(name, market, "eligible", len(eligible), flush=True)
            selected = eligible[0]
            for minutes in (1, 30, 1440):
                bars = await exchange.history(selected.symbol, minutes)
                print(name, selected.symbol, minutes, "closed", len(bars), flush=True)
                if len(bars) < 22:
                    return False
            await asyncio.sleep(6)
            later = {q.symbol: q for q in await exchange.quotes()}
            updates = sum(
                q.symbol in later
                and later[q.symbol].stamp > q.stamp
                and later[q.symbol].price != q.price
                for q in eligible
            )
            print(name, market, "price changes", updates)
            return bool(updates)
        except (
            RateLimited,
            httpx.HTTPError,
            ValueError,
            IndexError,
            KeyError,
            TypeError,
        ) as exc:
            print(name, market, type(exc).__name__, str(exc)[:120])
            return False


async def main():
    checks = [
        ("binance", "spot"),
        ("binance", "perpetual"),
        ("bybit", "spot"),
        ("bybit", "perpetual"),
        ("kraken", "spot"),
        ("coindcx", "spot"),
    ]
    results = [await probe(*test) for test in checks]
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
