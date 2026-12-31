import asyncio
import itertools
import json
import logging
import os
import time
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Literal

import httpx
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from sqlalchemy import create_engine, text
from websockets.exceptions import WebSocketException

from . import angel, discovery, horizons
from .engine import scan
from .filters import screening
from .providers import UNIVERSE, Binance, demo
from .timeframes import contiguous, resample

FEED = os.getenv("FEED", "demo")
if FEED not in ("demo", "binance", "angel"):
    raise ValueError("Unknown FEED")


def merge_history(existing, fetched):
    if not fetched or not contiguous(fetched):
        raise ValueError("Missing or discontinuous history")
    indexed = {b.end: b for b in fetched}
    # Preserve any newer closes received while the REST request was pending.
    indexed.update({b.end: b for b in existing if b.end > fetched[-1].end})
    merged = [indexed[t] for t in sorted(indexed)[-500:]]
    if not contiguous(merged):
        raise ValueError("Gap between history and stream")
    return merged


async def backfill(app):
    history = app.state.history
    provider = Binance()
    while True:
        for symbol, *_ in app.state.spot:
            now = int(time.time())
            series = history.get(symbol, [])
            if (
                len(series) >= 330
                and contiguous(series)
                and 0 <= now - series[-1].end < 75
            ):
                continue
            try:
                bars = await provider.history(symbol, now)
                history[symbol] = merge_history(history.get(symbol, []), bars)
            except (
                httpx.HTTPError,
                ValueError,
                TypeError,
                KeyError,
                IndexError,
            ) as error:
                logging.getLogger(__name__).warning(
                    "History unavailable %s %s", symbol, type(error).__name__
                )
        await asyncio.sleep(30)


async def ingest(app):
    history = app.state.history

    def publish(symbol, bar):
        series = history.setdefault(symbol, [])
        if not series or bar.end > series[-1].end:
            series.append(bar)
            del series[:-500]
            app.state.connection = "Receiving closed candles"

    delay = 1
    while True:
        try:
            await Binance().stream(publish, app.state.spot)
        except (WebSocketException, OSError, ValueError, KeyError) as error:
            app.state.connection = "Feed unavailable • retrying"
            logging.getLogger(__name__).warning(
                json.dumps({"event": "feed_retry", "error": type(error).__name__})
            )
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60)


def universe_for(state):
    if FEED == "angel":
        return [(c.symbol, c.exchange, None, None, None, None) for c in state.contracts]
    return UNIVERSE if FEED == "demo" else state.spot


async def binance_feed(app, count, minimum):
    jobs = []
    state = app.state
    try:
        while True:
            try:
                selected = (
                    await discovery.spot(count, minimum) if count else UNIVERSE[:3]
                )
            except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
                selected = []
            if selected != state.spot or not jobs:
                for job in jobs:
                    job.cancel()
                await asyncio.gather(*jobs, return_exceptions=True)
                jobs = []
                state.spot = selected
                state.history.clear()
                state.extended.clear()
                state.connection = (
                    "Connecting" if selected else "Discovery unavailable • retrying"
                )
                if selected:
                    jobs = [
                        asyncio.create_task(coro)
                        for coro in (longer_binance(state), ingest(app), backfill(app))
                    ]
            await asyncio.sleep(3600 if selected else 60)
    finally:
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)


async def longer_binance(state):
    provider = Binance()
    while True:
        for symbol, *_ in state.spot:
            store = state.extended.setdefault(symbol, {})
            for m in (30, 60, 240, 1440, 10080):
                now = int(time.time())
                end = horizons.boundary(now, m)
                if store.get(m) and store[m][-1].end == end:
                    continue
                try:
                    bars = await provider.history(symbol, now, m)
                    if (
                        not bars
                        or bars[-1].end != end
                        or any(
                            y.end - x.end != m * 60 for x, y in itertools.pairwise(bars)
                        )
                    ):
                        raise ValueError("Incomplete interval")
                    store[m] = bars
                except (httpx.HTTPError, ValueError, TypeError, KeyError, IndexError):
                    store.pop(m, None)
                await asyncio.sleep(0.25)
        await asyncio.sleep(60)


def extended(state, index, symbol, now):
    if FEED == "demo":
        return {
            m: horizons.synthetic(index, m, horizons.boundary(now, m))
            for m in horizons.LABELS
            if m >= 30
        }
    return state.extended.get(symbol, {})


def snapshot(app, now):
    rows = []
    for i, instrument in enumerate(universe_for(app.state)):
        bars = (
            demo(i, now) if FEED == "demo" else app.state.history.get(instrument[0], [])
        )
        gate = screening(instrument[1], bars, now)
        if FEED != "angel":
            row = scan(instrument, bars, now, FEED, eligible=gate == "Passed")
            row["filter"] = gate
            if gate != "Passed":
                row["status"] = gate
            rows.append(row)
            continue
        state = app.state
        contract = state.contracts[i]
        symbol = contract.symbol
        latest = list(angel.runs(bars))[-1] if bars else []
        row = scan(instrument, latest, now, FEED)
        row["filter"] = gate
        row["expiry"] = contract.expiry.isoformat()
        quote = state.quotes.get(symbol)
        if not contract.active(now):
            row["status"] = row["filter"] = "Expired"
        else:
            if quote and -1000 < now * 1000 - quote["timestamp"] < 30000:
                row["quote"] = quote
            status = state.rest_status or state.history_status.get(
                symbol, "Loading history"
            )
            if status != "Available":
                row["status"] = row["filter"] = status
            elif latest and now - latest[-1].end >= 75:
                row["status"] = "Historical only"
            else:
                row["status"] = "Observation only"
        rows.append(row)
    for i, row in enumerate(rows):
        series = extended(app.state, i, row["symbol"], now)
        fresh = {m: b for m, b in series.items() if b and 0 <= now - b[-1].end < m * 60}
        row.setdefault("frames", {}).update(horizons.summarize(fresh))
        row["modes"] = horizons.modes(row["frames"])
    rows.sort(key=lambda row: row["score"] or 0, reverse=True)
    return {"feed": FEED, "connection": app.state.connection, "now": now, "rows": rows}


async def refresh(app):
    while True:
        data = snapshot(app, int(time.time()))
        with app.state.db.begin() as conn:
            for row in data["rows"]:
                if row["time"]:
                    conn.execute(
                        text(
                            "INSERT INTO scans VALUES (:source,:symbol,:time,:payload) "
                            "ON CONFLICT DO NOTHING"
                        ),
                        {
                            "source": FEED,
                            "symbol": row["symbol"],
                            "time": row["time"],
                            "payload": json.dumps(
                                {k: v for k, v in row.items() if k != "candles"}
                            ),
                        },
                    )
        app.state.data = data
        await asyncio.sleep(3)


@asynccontextmanager
async def lifespan(app):
    app.state.db = create_engine(os.getenv("DATABASE_URL", "sqlite:///scanner.db"))
    with app.state.db.begin() as conn:
        conn.exec_driver_sql(
            (Path(__file__).parents[1] / "migrations/001.sql").read_text()
        )
    app.state.history = {}
    app.state.extended = {}
    if FEED == "binance":
        count = int(os.getenv("BINANCE_TOP", "0"))
        minimum = float(os.getenv("BINANCE_MIN_USDT", "0"))
        if not 0 <= count <= 50 or not 0 <= minimum < float("inf"):
            raise ValueError("Invalid Binance ranking configuration")
        app.state.spot = [] if count else UNIVERSE[:3]
    app.state.connection = "Simulated" if FEED == "demo" else "Connecting"
    if FEED == "angel":
        if os.getenv("ANGEL_ROOTS") and os.getenv("ANGEL_CONTRACTS"):
            raise ValueError("Choose ANGEL_ROOTS or ANGEL_CONTRACTS")
        app.state.contracts = (
            []
            if os.getenv("ANGEL_ROOTS")
            else angel.watchlist(os.getenv("ANGEL_CONTRACTS", ""))
        )
        app.state.quotes = {}
        app.state.history_status = {}
        app.state.rest_status = None
    app.state.data = snapshot(app, int(time.time()))
    tasks = [asyncio.create_task(refresh(app))]
    if FEED == "angel" and os.getenv("ANGEL_ROOTS"):
        tasks.append(asyncio.create_task(discovery.supervise(app.state)))
    elif FEED == "angel":
        provider = angel.SmartAPI(app.state.contracts)
        tasks.extend(
            [
                asyncio.create_task(provider.poll(app.state)),
                asyncio.create_task(provider.longer(app.state)),
                asyncio.create_task(provider.stream(app.state)),
            ]
        )
    if FEED == "binance":
        tasks.append(asyncio.create_task(binance_feed(app, count, minimum)))
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        app.state.db.dispose()


app = FastAPI(lifespan=lifespan)


@app.get("/history/{symbol}")
async def history(
    symbol: str,
    minutes: Literal["1", "5", "15", "30", "60", "240", "1440", "10080"] = "1",
):
    now = int(time.time())
    universe = universe_for(app.state)
    for i, instrument in enumerate(universe):
        if instrument[0] == symbol:
            if int(minutes) >= 30:
                candles = extended(app.state, i, symbol, now).get(int(minutes), [])
                if not candles:
                    raise HTTPException(503, "Interval unavailable")
                return {
                    "source": FEED,
                    "symbol": symbol,
                    "minutes": int(minutes),
                    "fresh": 0 <= now - candles[-1].end < int(minutes) * 60,
                    "candles": candles,
                }
            bars = demo(i, now) if FEED == "demo" else app.state.history.get(symbol, [])
            if not bars or (FEED != "angel" and not contiguous(bars)):
                raise HTTPException(503, "History incomplete")
            series = (
                angel.history_frames(bars, int(minutes))
                if FEED == "angel"
                else resample(bars, int(minutes))
            )
            return {
                "source": FEED,
                "symbol": symbol,
                "minutes": int(minutes),
                "fresh": 0 <= now - bars[-1].end < 75,
                "candles": series,
            }
    raise HTTPException(404, "Unknown symbol")


@app.get("/health")
def health():
    return {
        "feed": FEED,
        "fresh": time.time() - app.state.data["now"] < 10,
        "connection": app.state.connection,
    }


@app.get("/scan")
def current():
    if time.time() - app.state.data["now"] >= 10:
        raise HTTPException(503, "Scanner stalled")
    return app.state.data


@app.websocket("/stream")
async def stream(socket: WebSocket):
    await socket.accept()
    with suppress(WebSocketDisconnect):
        while time.time() - app.state.data["now"] < 10:
            await socket.send_json(current())
            await asyncio.sleep(3)
