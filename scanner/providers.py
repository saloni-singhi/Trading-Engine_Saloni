import asyncio
import json
import math
from typing import Protocol

import httpx
from pydantic import BaseModel, PositiveFloat, model_validator
from websockets.asyncio.client import connect


class Bar(BaseModel, allow_inf_nan=False):
    end: int
    open: PositiveFloat
    high: PositiveFloat
    low: PositiveFloat
    close: PositiveFloat
    volume: PositiveFloat

    @model_validator(mode="after")
    def valid(self):
        if (
            not self.low
            <= min(self.open, self.close)
            <= max(self.open, self.close)
            <= self.high
        ):
            raise ValueError("Invalid candle range")
        return self


class Crypto(Protocol):
    async def history(self, symbol: str, now: int) -> list[Bar]: ...
    async def stream(self, publish): ...


# Symbol, market, simulated reference, drift, lot, INR conversion
UNIVERSE = [
    ("BTCUSDT", "Crypto", 68400, 1, 0.001, 83),
    ("ETHUSDT", "Crypto", 3610, -1, 0.01, 83),
    ("SOLUSDT", "Crypto", 152, 0, 0.1, 83),
    ("NIFTY FUT", "Index", 24300, 1, 10, 1),
    ("BANKNIFTY FUT", "Index", 52100, -1, 5, 1),
    ("GOLD MINI", "MCX", 72200, 0, 1, 1),
    ("CRUDE OIL", "MCX", 6300, 1, 10, 1),
]


def aggregate(end, ticks):
    prices, volumes = zip(*ticks)
    return Bar(
        end=end,
        open=prices[0],
        high=max(prices),
        low=min(prices),
        close=prices[-1],
        volume=sum(volumes),
    )


def demo(index, now):
    _, _, base, drift, *_ = UNIVERSE[index]
    end = now // 60 * 60
    bars = []
    for offset in range(-499, 1):
        t = end // 60 + offset + index * 7
        price = base * (
            1
            + 0.012 * math.sin(t / 17)
            + 0.003 * math.cos(t / 3)
            + drift * 0.045 * math.sin(t / 43)
        )
        bars.append(
            aggregate(
                end + offset * 60,
                [
                    (price * (1 - drift * 0.0005), 200),
                    (price * 1.0007, 300),
                    (price * 0.9993, 300),
                    (price, 500 + 200 * math.sin(t)),
                ],
            )
        )
    return bars


def closed_bar(k):
    if k["x"] is not True:
        return None
    if (k["T"] + 1) % 60000:
        raise ValueError("Unaligned close")
    return Bar(
        end=(k["T"] + 1) // 1000,
        open=k["o"],
        high=k["h"],
        low=k["l"],
        close=k["c"],
        volume=k["v"],
    )


class Binance:
    async def history(self, symbol, now, minutes=1):
        from .horizons import LABELS
        from .horizons import boundary as floor

        duration = minutes * 60000
        boundary = floor(now, minutes) * 1000
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get(
                "https://api.binance.com/api/v3/klines",
                params={
                    "symbol": symbol,
                    "interval": LABELS.get(minutes, "1m"),
                    "limit": 500,
                    "endTime": boundary - 1,
                },
            )
            response.raise_for_status()
            bars = []
            for row in response.json():
                start, opening, high, low, close, volume, end = row[:7]
                if (
                    start != floor(start // 1000, minutes) * 1000
                    or end != start + duration - 1
                ):
                    raise ValueError("Malformed minute candle")
                if end < boundary:
                    bars.append(
                        Bar(
                            end=(end + 1) // 1000,
                            open=opening,
                            high=high,
                            low=low,
                            close=close,
                            volume=volume,
                        )
                    )
            return bars

    async def stream(self, publish, instruments=None):
        streams = "/".join(
            s.lower() + "@kline_1m" for s, *_ in (instruments or UNIVERSE[:3])
        )
        async with connect(
            "wss://stream.binance.com:9443/stream?streams=" + streams, open_timeout=8
        ) as socket:
            while True:
                k = json.loads(await asyncio.wait_for(socket.recv(), 15))["data"]["k"]
                if bar := closed_bar(k):
                    publish(k["s"], bar)
