"""Public read-only exchange adapters. No private API routes or credentials."""

import asyncio
import re
import time
from email.utils import parsedate_to_datetime

from pydantic import BaseModel, Field, PositiveFloat

from .providers import Bar


class Settings(BaseModel, allow_inf_nan=False):
    streaming: bool = True
    symbols: str = ""
    providers: str = "bybit,binance,kraken"
    market: str = Field(default="spot", pattern="^(spot|perpetual)$")
    top: int = Field(default=50, ge=1, le=50)
    turnover: PositiveFloat = 1_000_000
    depth: PositiveFloat = 100
    spread: PositiveFloat = Field(default=0.001, le=0.01)
    fees: PositiveFloat = 0.002
    slippage: PositiveFloat = 0.0004
    min_rr: PositiveFloat = 2
    min_score: int = Field(default=70, ge=60, le=100)
    atr_multiple: PositiveFloat = 2
    breakout_volume: PositiveFloat = 1.2
    momentum: int = Field(default=60, gt=50, lt=100)
    strategies: str = (
        "EMA pullback,VWAP retest,Volume breakout,Breakout retest,RSI momentum"
    )

    def wants(self, venue, symbol):
        if not self.symbols.strip():
            return True
        for asset in self.symbols.upper().split(","):
            asset = asset.strip()
            name = (
                ("XBT" if asset == "BTC" else asset) + "USD"
                if venue == "kraken"
                else asset + "USDT"
            )
            if symbol == name:
                return True
        return False

    def venues(self):
        names = list(dict.fromkeys(n.strip() for n in self.providers.split(",")))
        if not set(names) <= {"bybit", "binance", "kraken"}:
            raise ValueError("Unknown public exchange")
        if self.market == "perpetual":
            names = [n for n in names if n != "kraken"]
        if not names:
            raise ValueError("No compatible exchange")
        return names


class Quote(BaseModel, allow_inf_nan=False):
    symbol: str
    price: PositiveFloat
    bid: PositiveFloat
    ask: PositiveFloat
    turnover: PositiveFloat
    volume: PositiveFloat
    depth: float = Field(ge=0)
    stamp: float
    funding: float | None = None
    interest: float | None = Field(default=None, ge=0)

    @property
    def spread(self):
        return (self.ask - self.bid) / self.bid

    def eligible(self, now, cfg):
        return (
            -2 <= now - self.stamp < 15
            and self.turnover >= cfg.turnover
            and self.depth >= cfg.depth
            and 0 < self.spread <= cfg.spread
            and self.bid * 0.99 <= self.price <= self.ask * 1.01
        )


def parse_history(rows, venue, minutes, now):
    interval = 60 * minutes
    result = {}
    for row in rows:
        start = int(row[0]) if venue == "kraken" else int(row[0]) // 1000
        if start % interval or (venue != "kraken" and int(row[0]) % 1000):
            raise ValueError("Unaligned candle")
        if start + interval > now:
            continue
        if venue == "binance" and int(row[6]) + 1 != (start + interval) * 1000:
            raise ValueError("Invalid close time")
        volume = row[6] if venue == "kraken" else row[5]
        if float(volume) == 0:
            continue
        bar = Bar(
            end=start + interval,
            open=row[1],
            high=row[2],
            low=row[3],
            close=row[4],
            volume=volume,
        )
        if bar.end in result and result[bar.end] != bar:
            raise ValueError("Conflicting candle")
        result[bar.end] = bar
    # Use only the most recent continuous run, without filling gaps.
    end = int(now) // interval * interval
    bars = []
    while end in result:
        bars.append(result[end])
        end -= interval
    return bars[::-1]


class RateLimited(Exception):
    def __init__(self, delay):
        self.delay = delay


class Exchange:
    def __init__(self, name, cfg, client):
        self.name = name
        self.cfg = cfg
        self.client = client
        self.perp = cfg.market == "perpetual"
        self.base = {
            "bybit": "https://api.bybit.com/v5/market/",
            "binance": "https://fapi.binance.com/fapi/v1/"
            if self.perp
            else "https://api.binance.com/api/v3/",
            "kraken": "https://api.kraken.com/0/public/",
        }[name]
        self.category = "linear" if self.perp else "spot"
        self.instruments = {}
        self.updated = 0
        self.lock = asyncio.Lock()
        self.next_call = 0
        self.interest = {}

    async def get(self, path, **params):
        async with self.lock:
            await asyncio.sleep(max(0, self.next_call - time.monotonic()))
            self.next_call = time.monotonic() + (1.1 if self.name == "kraken" else 0.21)
        response = await self.client.get(self.base + path, params=params)
        if response.status_code in (418, 429):
            delay = response.headers.get("Retry-After", "60")
            if not delay.isdigit():
                delay = max(60, parsedate_to_datetime(delay).timestamp() - time.time())
            raise RateLimited(max(60, float(delay)))
        response.raise_for_status()
        body = response.json()
        if self.name == "bybit":
            if body["retCode"] == 10006:
                raise RateLimited(60)
            if body["retCode"] != 0:
                raise ValueError("Exchange rejected request")
            return body["result"], int(body["time"]) / 1000
        if self.name == "kraken":
            if body["error"]:
                raise RateLimited(60)
            return body["result"], parsedate_to_datetime(
                response.headers["Date"]
            ).timestamp()
        return body, None

    async def discover(self):
        instruments = {}
        if self.name == "bybit":
            cursor = ""
            for _ in range(10):
                params = {"category": self.category}
                if self.perp:
                    params.update(limit=1000, cursor=cursor)
                page, _ = await self.get("instruments-info", **params)
                for r in page["list"]:
                    if (
                        r["status"] == "Trading"
                        and r["quoteCoin"] == "USDT"
                        and (not self.perp or r["contractType"] == "LinearPerpetual")
                    ):
                        instruments[r["symbol"]] = r["symbol"]
                cursor = page.get("nextPageCursor")
                if not cursor or not self.perp:
                    break
        elif self.name == "binance":
            info, _ = await self.get("exchangeInfo")
            for r in info["symbols"]:
                if (
                    r["status"] == "TRADING"
                    and r["quoteAsset"] == "USDT"
                    and (
                        r.get("contractType") == "PERPETUAL"
                        if self.perp
                        else r.get("isSpotTradingAllowed")
                    )
                ):
                    instruments[r["symbol"]] = r["symbol"]
        else:
            pairs, _ = await self.get("AssetPairs")
            for code, r in pairs.items():
                if (
                    r.get("status") == "online"
                    and r["quote"] == "ZUSD"
                    and not code.endswith(".d")
                ):
                    instruments[code] = r["altname"]
        self.instruments = {
            k: v
            for k, v in instruments.items()
            if re.fullmatch("[A-Z0-9]+", v)
            and v.removesuffix("USDT" if self.name != "kraken" else "USD")
            not in {"USDC", "USDT", "DAI", "FDUSD", "TUSD", "USDE", "USDS", "PYUSD"}
        }
        self.updated = time.time()

    async def quotes(self):
        if not self.instruments or time.time() - self.updated >= 3600:
            await self.discover()
        books = {}
        rates = {}
        if self.name == "bybit":
            page, stamp = await self.get("tickers", category=self.category)
            rows = {r["symbol"]: r for r in page["list"]}
        elif self.name == "kraken":
            rows, stamp = await self.get("Ticker")
        else:
            tickers, _ = await self.get("ticker/24hr")
            rows = {r["symbol"]: r for r in tickers}
            if self.perp:
                book, _ = await self.get("ticker/bookTicker")
                books = {r["symbol"]: r for r in book}
                funding, _ = await self.get("premiumIndex")
                rates = {r["symbol"]: r["lastFundingRate"] for r in funding}
        quotes = []
        for code, symbol in self.instruments.items():
            if code not in rows:
                continue
            r = rows[code]
            try:
                if self.name == "kraken":
                    bid, bsize = r["b"][0], r["b"][2]
                    ask, asize = r["a"][0], r["a"][2]
                    price, volume = r["c"][0], r["v"][1]
                    turnover = float(volume) * float(r["p"][1])
                elif self.name == "bybit":
                    bid, bsize, ask, asize = (
                        r["bid1Price"],
                        r["bid1Size"],
                        r["ask1Price"],
                        r["ask1Size"],
                    )
                    price, volume, turnover = (
                        r["lastPrice"],
                        r["volume24h"],
                        r["turnover24h"],
                    )
                else:
                    b = books[code] if self.perp else r
                    stamp = (
                        min(int(r["closeTime"]), int(b.get("time", r["closeTime"])))
                        / 1000
                    )
                    bid, bsize, ask, asize = (
                        b["bidPrice"],
                        b["bidQty"],
                        b["askPrice"],
                        b["askQty"],
                    )
                    price, volume, turnover = (
                        r["lastPrice"],
                        r["volume"],
                        r["quoteVolume"],
                    )
                depth = min(float(bid) * float(bsize), float(ask) * float(asize))
                q = Quote(
                    symbol=symbol,
                    price=price,
                    volume=volume,
                    turnover=turnover,
                    stamp=stamp,
                    bid=bid,
                    ask=ask,
                    depth=depth,
                    funding=r.get("fundingRate") or rates.get(code),
                    interest=r.get("openInterest") or None,
                )
                if -2 <= time.time() - q.stamp < 15 and q.spread > 0:
                    quotes.append(q)
            except (ValueError, KeyError, TypeError, IndexError):
                continue
        if not quotes:
            raise ValueError("No fresh eligible instruments")
        return sorted(quotes, key=lambda q: (-q.turnover, q.symbol))

    async def history(self, symbol, minutes):
        now = time.time()
        if self.name == "kraken":
            data, _ = await self.get("OHLC", pair=symbol, interval=minutes)
            rows = next((v for k, v in data.items() if k != "last"), [])
        elif self.name == "bybit":
            data, _ = await self.get(
                "kline",
                category=self.category,
                symbol=symbol,
                interval="D" if minutes == 1440 else str(minutes),
                limit=500,
            )
            rows = data["list"]
        else:
            rows, _ = await self.get(
                "klines",
                symbol=symbol,
                interval={1: "1m", 30: "30m", 1440: "1d"}[minutes],
                limit=500,
            )
        return parse_history(rows, self.name, minutes, now)
