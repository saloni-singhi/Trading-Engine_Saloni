"""Opt-in public API smoke test. Never replace a failed request with fixtures."""

import argparse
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
            expected = (
                ["XBTUSD", "ETHUSD", "SOLUSD"]
                if name == "kraken"
                else ["BTCUSDT", "ETHUSDT", "SOLUSDT"]
            )
            checked = []
            for symbol in expected:
                selected = next((q for q in first if q.symbol == symbol), None)
                if not selected:
                    print(name, market, symbol, "No verified quote")
                    continue
                if market == "perpetual" and name == "binance":
                    result, _ = await exchange.get("openInterest", symbol=symbol)
                    if result["symbol"] != symbol:
                        raise ValueError("Open interest asset mismatch")
                    selected.interest = float(result["openInterest"])
                print(
                    name,
                    market,
                    symbol,
                    "USD" if name == "kraken" else "USDT",
                    selected.model_dump(),
                    flush=True,
                )
                if not selected.eligible(time.time(), cfg):
                    continue
                ready = True
                for minutes in (1, 30, 1440):
                    bars = await exchange.history(symbol, minutes)
                    print(
                        name,
                        symbol,
                        minutes,
                        "closed",
                        len(bars),
                        "last",
                        bars[-1].model_dump() if bars else None,
                        flush=True,
                    )
                    if len(bars) < {1: 345, 30: 184, 1440: 22}[minutes]:
                        ready = False
                if ready:
                    checked.append(selected)
            await asyncio.sleep(6)
            later = {q.symbol: q for q in await exchange.quotes()}
            updates = sum(
                q.symbol in later
                and later[q.symbol].stamp > q.stamp
                and later[q.symbol].price != q.price
                for q in checked
            )
            print(name, market, "price changes", updates)
            return bool(updates) and len(checked) == 3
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
    parser = argparse.ArgumentParser()
    parser.add_argument("--provider", choices=["bybit", "binance", "kraken", "coindcx"])
    parser.add_argument("--market", choices=["spot", "perpetual"])
    args = parser.parse_args()
    checks = [
        (name, market)
        for name, market in checks
        if (not args.provider or args.provider == name)
        and (not args.market or args.market == market)
    ]
    if not checks:
        parser.error("No matching adapter")
    results = [await probe(*test) for test in checks]
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
