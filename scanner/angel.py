"""Angel One SmartAPI market data only. Authentication is supplied by the operator."""

import asyncio
import json
import os
import re
import struct
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from itertools import groupby

import httpx
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus, WebSocketException

from .providers import Bar
from .timeframes import resample

IST = timezone(timedelta(hours=5, minutes=30))
SEGMENTS = {"NFO": 2, "MCX": 5}
CANDLES = "https://apiconnect.angelone.in/rest/secure/angelbroking/historical/v1/getCandleData"
SOCKET = "wss://smartapisocket.angelone.in/smart-stream"
PACKET = struct.Struct("<BB25sqqq")


@dataclass(frozen=True)
class Contract:
    exchange: str
    symbol: str
    token: str
    expiry: date

    def active(self, now):
        return datetime.fromtimestamp(now, IST).date() <= self.expiry


def watchlist(value):
    items = []
    try:
        for spec in value.split(","):
            exchange, symbol, token, expiry = spec.strip().split(":")
            if (
                exchange not in SEGMENTS
                or not re.fullmatch(r"[A-Z0-9&._-]{1,60}", symbol)
                or not re.fullmatch(r"[0-9]{1,24}", token)
                or any(
                    c.symbol == symbol or (c.exchange, c.token) == (exchange, token)
                    for c in items
                )
            ):
                raise ValueError
            items.append(Contract(exchange, symbol, token, date.fromisoformat(expiry)))
        if len(items) > 10:
            raise ValueError
    except ValueError:
        raise ValueError(
            "Configure 1–10 unique ANGEL_CONTRACTS using exchange:symbol:token:YYYY-MM-DD"
        ) from None
    return items


def parse_bars(rows, now, minutes=1, exchange="NFO"):
    result = {}
    for stamp, opening, high, low, close, volume in rows:
        start = datetime.fromisoformat(stamp)
        if start.tzinfo is None:
            start = start.replace(tzinfo=IST)
        if start.second or start.microsecond:
            raise ValueError("Misaligned candle")
        local = start.astimezone(IST)
        if minutes == 1440:
            from .filters import MCX_END

            close = (
                MCX_END
                if exchange == "MCX"
                else datetime.strptime("15:30", "%H:%M").time()
            )
            end = int(datetime.combine(local.date(), close, IST).timestamp())
        else:
            end = int(start.timestamp()) + minutes * 60
        if end <= now and float(volume) != 0:
            result[end] = Bar(
                end=end, open=opening, high=high, low=low, close=close, volume=volume
            )
    return [result[k] for k in sorted(result)[-500:]]


def runs(bars):
    # Never bridge a session break or fill a missing minute.
    for _, group in groupby(enumerate(bars), lambda pair: pair[1].end - 60 * pair[0]):
        yield [bar for _, bar in group]


def history_frames(bars, minutes):
    return [bar for run in runs(bars) for bar in resample(run, minutes)]


def decode(packet, lookup, now):
    mode, segment, raw, _, stamp, price = PACKET.unpack(packet)
    contract = lookup.get((segment, raw.rstrip(b"\0").decode("ascii")))
    if (
        mode != 1
        or not contract
        or not contract.active(now)
        or price <= 0
        or not 0 <= now * 1000 - stamp < 30000
    ):
        return None
    return contract.symbol, {"price": price / 100, "timestamp": stamp}


class DirectSocket(connect):
    def process_redirect(self, exc):
        # Never forward authentication headers to a redirected host.
        return exc


class SessionExpired(Exception):
    pass


class SmartAPI:
    def __init__(self, contracts):
        self.contracts = contracts
        self.key = os.getenv("ANGEL_API_KEY")
        self.jwt = os.getenv("ANGEL_JWT", "").removeprefix("Bearer ").strip()
        self.client = os.getenv("ANGEL_CLIENT_CODE")
        self.feed = os.getenv("ANGEL_FEED_TOKEN")
        self.network = {
            header: os.getenv("ANGEL_" + name)
            for header, name in (
                ("X-ClientLocalIP", "LOCAL_IP"),
                ("X-ClientPublicIP", "PUBLIC_IP"),
                ("X-MACAddress", "MAC_ADDRESS"),
            )
        }

    async def history(self, client, contract, now, minutes=1):
        def local(t):
            return datetime.fromtimestamp(t, IST).strftime("%Y-%m-%d %H:%M")

        response = await client.post(
            CANDLES,
            headers={
                "Authorization": "Bearer " + self.jwt,
                "X-PrivateKey": self.key,
                "X-UserType": "USER",
                "X-SourceID": "WEB",
                "Accept": "application/json",
                **self.network,
            },
            json={
                "exchange": contract.exchange,
                "symboltoken": contract.token,
                "interval": {1: "ONE_MINUTE", 30: "THIRTY_MINUTE", 1440: "ONE_DAY"}[
                    minutes
                ],
                "fromdate": local(now - {1: 7, 30: 60, 1440: 300}[minutes] * 86400),
                "todate": local(now - 60),
            },
        )
        if response.status_code in (401, 403):
            raise SessionExpired
        response.raise_for_status()
        body = response.json()
        if body.get("status") is not True:
            if body.get("errorcode") in ("AG8001", "AG8002", "AG8003", "AB1010"):
                raise SessionExpired
            raise ValueError("History rejected")
        return parse_bars(body["data"] or [], now, minutes, contract.exchange)

    async def poll(self, state):
        if not all([self.key, self.jwt, *self.network.values()]):
            state.rest_status = "History configuration missing"
            return
        async with httpx.AsyncClient(timeout=10, follow_redirects=False) as client:
            while True:
                for c in self.contracts:
                    now = int(time.time())
                    if not c.active(now):
                        state.history_status[c.symbol] = "Expired"
                        continue
                    try:
                        bars = state.history.get(c.symbol, [])
                        if not bars or bars[-1].end < now // 60 * 60:
                            state.history[c.symbol] = await self.history(client, c, now)
                        state.history_status[c.symbol] = (
                            "Available" if state.history[c.symbol] else "Empty"
                        )
                    except SessionExpired:
                        state.rest_status = "History access denied • check session"
                        return
                    except (
                        httpx.HTTPError,
                        ValueError,
                        TypeError,
                        KeyError,
                        AttributeError,
                        OverflowError,
                    ):
                        state.history_status[c.symbol] = "History unavailable"
                    await asyncio.sleep(1)
                await asyncio.sleep(62 - time.time() % 60)

    async def longer(self, state):
        from .horizons import indian_frames

        if not all([self.key, self.jwt, *self.network.values()]):
            return
        async with httpx.AsyncClient(timeout=15) as client:
            while True:
                for c in self.contracts:
                    if not c.active(time.time()):
                        continue
                    now = int(time.time())
                    try:
                        halves = await self.history(client, c, now, 30)
                        await asyncio.sleep(1)
                        days = await self.history(client, c, now, 1440)
                        state.extended[c.symbol] = indian_frames(
                            halves, days, c.exchange, now
                        )
                    except SessionExpired:
                        return
                    except (
                        httpx.HTTPError,
                        ValueError,
                        KeyError,
                        TypeError,
                        AttributeError,
                        OverflowError,
                    ):
                        state.extended.pop(c.symbol, None)
                    await asyncio.sleep(1)
                await asyncio.sleep(905 - time.time() % 900)

    async def subscribe(self, state):
        lookup = {
            (SEGMENTS[c.exchange], c.token): c
            for c in self.contracts
            if c.active(time.time())
        }
        groups = [
            {
                "exchangeType": segment,
                "tokens": [token for code, token in lookup if code == segment],
            }
            for segment in SEGMENTS.values()
        ]
        if not lookup:
            state.connection = "Contracts expired"
            return
        headers = {
            "Authorization": "Bearer " + self.jwt,
            "x-api-key": self.key,
            "x-client-code": self.client,
            "x-feed-token": self.feed,
        }
        async with DirectSocket(
            SOCKET, additional_headers=headers, open_timeout=10, ping_interval=10
        ) as socket:
            await socket.send(
                json.dumps(
                    {
                        "correlationID": "meridian01",
                        "action": 1,
                        "params": {
                            "mode": 1,
                            "tokenList": [g for g in groups if g["tokens"]],
                        },
                    }
                )
            )
            state.connection = "Awaiting quotes"
            next_ping = time.monotonic() + 10
            last_message = time.monotonic()
            while True:
                if time.monotonic() >= next_ping:
                    await socket.send("ping")
                    next_ping = time.monotonic() + 10
                if time.monotonic() - last_message > 30:
                    raise TimeoutError
                try:
                    packet = await asyncio.wait_for(
                        socket.recv(), max(0.01, next_ping - time.monotonic())
                    )
                except TimeoutError:
                    continue
                last_message = time.monotonic()
                if packet in ("pong", b"pong"):
                    continue
                if not isinstance(packet, bytes):
                    raise ConnectionError("Subscription rejected")
                tick = decode(packet, lookup, time.time())
                if tick:
                    symbol, quote = tick
                    if quote["timestamp"] > state.quotes.get(symbol, {}).get(
                        "timestamp", 0
                    ):
                        state.quotes[symbol] = quote
                        state.connection = "Stream connected"

    async def stream(self, state):
        if not all([self.key, self.jwt, self.client, self.feed]):
            state.connection = "Stream configuration missing"
            return
        delay = 1
        while True:
            try:
                await self.subscribe(state)
                return
            except (WebSocketException, OSError, ValueError, struct.error) as exc:
                state.quotes.clear()
                if isinstance(exc, InvalidStatus) and exc.response.status_code in (
                    401,
                    403,
                ):
                    state.connection = "Stream access denied • check session"
                    return
                state.connection = "Stream unavailable • retrying"
                await asyncio.sleep(delay)
                delay = min(60, delay * 2)
