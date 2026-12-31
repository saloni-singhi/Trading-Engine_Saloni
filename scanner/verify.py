"""Check the actual local scanner's rolling snapshots. No demo inputs."""

import argparse
import asyncio
import json
import time

from websockets.asyncio.client import connect


def inspect(data, expected, require_stream):
    if data["feed"] != "live" or abs(time.time() - data["now"]) >= 10:
        raise ValueError("Expected fresh live snapshots")
    if data["venue"] != expected:
        return {}
    valid = {}
    for row in data["rows"]:
        q = row["quote"]
        if not q or not (
            -2 <= time.time() - q["stamp"] < 15
            and 0 < q["bid"] < q["ask"]
            and q["volume"] > 0
        ):
            continue
        if row["status"] != "Scanning" or (
            require_stream and row["transport"] != "STREAMING"
        ):
            continue
        if not row.get("ready"):
            continue
        for signal in row["signals"]:
            side = signal["side"]
            if (
                signal["venue"] != expected
                or signal["market"] != data["market"]
                or (data["market"] == "spot" and side < 0)
            ):
                raise ValueError("Signal provenance mismatch")
            risk = side * (signal["entry"] - signal["stop"])
            rewards = [side * (t - signal["entry"]) for t in signal["targets"]]
            cost = signal["cost"]
            if not (
                risk > 0
                and 0 < rewards[0] < rewards[1] < rewards[2]
                and abs((rewards[-1] - cost) / (risk + cost) - signal["rr"]) < 1e-6
            ):
                raise ValueError("Signal level or net reward mismatch")
        valid[row["symbol"]] = q
    return valid


async def main(args):
    first = {}
    changed = set()
    best = 0
    try:
        async with asyncio.timeout(args.timeout):
            async with connect(
                f"ws://127.0.0.1:{args.port}/stream", max_size=8 * 1024 * 1024
            ) as ws:
                while True:
                    data = json.loads(await ws.recv())
                    quotes = inspect(data, args.provider, args.streaming)
                    for symbol, q in quotes.items():
                        if symbol not in first:
                            first[symbol] = q
                        elif (
                            first[symbol]["stamp"] < q["stamp"]
                            and first[symbol]["price"] != q["price"]
                        ):
                            changed.add(symbol)
                    best = max(best, len(quotes))
                    print(
                        data["connection"],
                        data.get("transport"),
                        len(quotes),
                        "ready;",
                        len(changed),
                        "changed",
                        flush=True,
                    )
                    if len(quotes) >= args.count and changed.intersection(quotes):
                        print(
                            "Verified",
                            args.provider,
                            data["market"],
                            "with all eight timeframes",
                        )
                        return 0
    except TimeoutError:
        print("Not verified. Maximum simultaneous ready instruments:", best)
        return 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("provider", choices=["bybit", "binance", "kraken"])
    parser.add_argument("--count", type=int, default=3, choices=range(1, 51))
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--streaming", action="store_true")
    raise SystemExit(asyncio.run(main(parser.parse_args())))
