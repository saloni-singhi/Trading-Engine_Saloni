"""Public market streams. Keep event ordering independent per instrument and channel."""

import asyncio
import json
import time
from datetime import datetime

from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from .connectivity import WS
from .providers import Bar


def routes(provider, symbols):
    if provider.name == "binance":
        books = [s.lower() + "@bookTicker" for s in symbols]
        trades = [
            s.lower() + suffix for s in symbols for suffix in ("@aggTrade", "@kline_1m")
        ]
        pairs = (
            [(WS[1], books), (WS[2], trades)]
            if provider.perp
            else [(WS[0], books + trades)]
        )
        return [
            (url, [{"method": "SUBSCRIBE", "params": args, "id": 1}])
            for url, args in pairs
        ]
    if provider.name == "bybit":
        args = [
            f"{channel}.{symbol}"
            for symbol in symbols
            for channel in ("publicTrade", "orderbook.1", "kline.1")
        ]
        return [
            (
                WS[4 if provider.perp else 3],
                [
                    {"op": "subscribe", "args": args[i : i + 10]}
                    for i in range(0, len(args), 10)
                ],
            )
        ]
    pairs = [kraken_pair(s) for s in symbols]
    return [
        (
            WS[5],
            [
                {
                    "method": "subscribe",
                    "params": {
                        "symbol": pairs,
                        "channel": channel,
                        "snapshot": False,
                        **extras,
                    },
                }
                for channel, extras in (
                    ("ticker", {"event_trigger": "bbo"}),
                    ("trade", {}),
                    ("ohlc", {"interval": 1}),
                )
            ],
        )
    ]


def kraken_pair(symbol):
    base = symbol.removesuffix("USD")
    return {"XBT": "BTC", "XDG": "DOGE"}.get(base, base) + "/USD"


def epoch(value):
    return datetime.fromisoformat(value).timestamp()


def decode(name, message, received, aliases):
    """Yield (instrument, channel, sequence, time, payload) without trusting acknowledgments."""
    if message.get("success") is False or "error" in message or "code" in message:
        raise ValueError("Subscription rejected")
    if name == "binance":
        s = message.get("s")
        if message.get("e") == "aggTrade":
            yield (
                s,
                "trade",
                int(message["a"]),
                message["T"] / 1000,
                float(message["p"]),
            )
        elif "k" in message:
            k = message["k"]
            if k["x"] is True and k["i"] == "1m" and k["T"] == k["t"] + 59999:
                yield (
                    s,
                    "candle",
                    k["t"],
                    (k["T"] + 1) / 1000,
                    [k[f] for f in ("o", "h", "l", "c", "v")],
                )
        elif "u" in message:
            yield (
                s,
                "book",
                int(message["u"]),
                message["E"] / 1000 if "E" in message else received,
                [message[x] for x in ("b", "B", "a", "A")],
            )
    elif name == "bybit" and "topic" in message:
        topic = message["topic"]
        s = topic.split(".")[-1]
        data = message["data"]
        if topic.startswith("publicTrade."):
            for row in data:
                if row["s"] == s:
                    yield s, "trade", None, row["T"] / 1000, float(row["p"])
        elif (
            topic.startswith("orderbook.1.")
            and data["s"] == s
            and data["b"]
            and data["a"]
        ):
            yield (
                s,
                "book",
                int(data["seq"]),
                message["ts"] / 1000,
                data["b"][0] + data["a"][0],
            )
        elif topic.startswith("kline.1."):
            for row in data:
                if row["confirm"] is True and row["end"] == row["start"] + 59999:
                    yield (
                        s,
                        "candle",
                        row["start"],
                        (row["end"] + 1) / 1000,
                        [row[k] for k in ("open", "high", "low", "close", "volume")],
                    )
    elif name == "kraken" and message.get("channel") in ("trade", "ticker", "ohlc"):
        for row in message["data"]:
            s = aliases.get(row["symbol"])
            if message["channel"] == "ticker":
                yield (
                    s,
                    "book",
                    None,
                    epoch(row["timestamp"]) if row.get("timestamp") else received,
                    [row[k] for k in ("bid", "bid_qty", "ask", "ask_qty")],
                )
            elif message["channel"] == "trade":
                yield s, "trade", row["trade_id"], epoch(row["timestamp"]), row["price"]
            else:
                start = epoch(row["interval_begin"])
                yield (
                    s,
                    "partial",
                    None,
                    start,
                    [row[k] for k in ("open", "high", "low", "close", "volume")],
                )


class Events:
    def __init__(self, scanner, name, symbols):
        self.scanner = scanner
        self.name = name
        self.symbols = set(symbols)
        self.aliases = {kraken_pair(s): s for s in symbols}
        self.previous = {}
        self.partial = {}

    def receive(self, message, now):
        for symbol, channel, seq, stamp, values in decode(
            self.name, message, now, self.aliases
        ):
            if symbol not in self.symbols:
                continue
            if channel == "partial":
                # Kraken has no closed flag. Publish only after a newer interval starts.
                if stamp % 60 or not 0 <= now - stamp < 60:
                    continue
                prev = self.partial.get(symbol)
                if prev and stamp < prev[0]:
                    continue
                self.partial[symbol] = (stamp, values)
                if not prev or stamp != prev[0] + 60:
                    continue
                channel, values = "candle", prev[1]
            key = (symbol, channel)
            old = self.previous.get(key)
            if not -2 <= now - stamp < (60 if channel == "candle" else 15):
                continue
            if old and (
                stamp < old[0]
                or (seq is not None and seq <= old[1])
                or (seq is None and stamp == old[0])
            ):
                continue
            if channel == "candle" and stamp > now:
                continue
            self.previous[key] = (stamp, seq)
            if channel == "candle":
                if stamp % 60 or stamp > now or float(values[4]) <= 0:
                    continue
                self.scanner.closed(
                    symbol,
                    Bar(
                        end=int(stamp),
                        open=values[0],
                        high=values[1],
                        low=values[2],
                        close=values[3],
                        volume=values[4],
                    ),
                )
            else:
                self.scanner.observe(symbol, channel, stamp, values, now)


async def listen(url, messages, events):
    async with connect(
        url, open_timeout=10, ping_interval=15, ping_timeout=10, close_timeout=3
    ) as socket:
        for message in messages:
            await socket.send(json.dumps(message))
            await asyncio.sleep(0.12)
        deadline = time.monotonic() + 18
        while True:
            if events.name == "bybit" and time.monotonic() >= deadline:
                await socket.send('{"op":"ping"}')
                deadline = time.monotonic() + 18
            raw = await asyncio.wait_for(socket.recv(), 25)
            events.receive(json.loads(raw), time.time())


async def stream(scanner, provider):
    delay = 2
    while True:
        symbols = sorted(scanner.tracked())
        if not symbols:
            await asyncio.sleep(1)
            continue
        events = Events(scanner, provider.name, symbols)
        jobs = [
            asyncio.create_task(listen(url, messages, events))
            for url, messages in routes(provider, symbols)
        ]
        started = time.monotonic()
        try:
            while sorted(scanner.tracked()) == symbols:
                done, _ = await asyncio.wait(
                    jobs, timeout=2, return_when=asyncio.FIRST_COMPLETED
                )
                if done:
                    for job in done:
                        job.result()
                    break
        except (
            WebSocketException,
            OSError,
            ValueError,
            KeyError,
            IndexError,
            TypeError,
            AttributeError,
        ) as exc:
            code = getattr(getattr(exc, "response", None), "status_code", None)
            if code in (403, 451):
                delay = 900
            elif code == 429:
                delay = max(60, delay)
        finally:
            for job in jobs:
                job.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)
            scanner.disconnect("Stream subscription interrupted")
        if time.monotonic() - started > 60:
            delay = 2
        await asyncio.sleep(delay)
        delay = min(delay * 2, 120)
