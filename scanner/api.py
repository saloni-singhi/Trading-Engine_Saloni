import asyncio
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

from . import angel
from .engine import scan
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
        for symbol, *_ in UNIVERSE[:3]:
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
            await Binance().stream(publish)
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
    return UNIVERSE if FEED == "demo" else UNIVERSE[:3]


def snapshot(app, now):
    rows = []
    for i, instrument in enumerate(universe_for(app.state)):
        bars = (
            demo(i, now) if FEED == "demo" else app.state.history.get(instrument[0], [])
        )
        if FEED != "angel":
            rows.append(scan(instrument, bars, now, FEED))
            continue
        state = app.state
        contract = state.contracts[i]
        symbol = contract.symbol
        latest = list(angel.runs(bars))[-1] if bars else []
        row = scan(instrument, latest, now, FEED)
        row["expiry"] = contract.expiry.isoformat()
        quote = state.quotes.get(symbol)
        if not contract.active(now):
            row["status"] = "Expired"
        else:
            if quote and -1000 < now * 1000 - quote["timestamp"] < 30000:
                row["quote"] = quote
            status = state.rest_status or state.history_status.get(
                symbol, "Loading history"
            )
            if status != "Available":
                row["status"] = status
            elif latest and now - latest[-1].end >= 75:
                row["status"] = "Historical only"
            else:
                row["status"] = "Observation only"
        rows.append(row)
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
    app.state.connection = "Simulated" if FEED == "demo" else "Connecting"
    if FEED == "angel":
        app.state.contracts = angel.watchlist(os.getenv("ANGEL_CONTRACTS", ""))
        app.state.quotes = {}
        app.state.history_status = {}
        app.state.rest_status = None
    app.state.data = snapshot(app, int(time.time()))
    tasks = [asyncio.create_task(refresh(app))]
    if FEED == "angel":
        provider = angel.SmartAPI(app.state.contracts)
        tasks.extend(
            [
                asyncio.create_task(provider.poll(app.state)),
                asyncio.create_task(provider.stream(app.state)),
            ]
        )
    if FEED == "binance":
        tasks.extend(
            [asyncio.create_task(ingest(app)), asyncio.create_task(backfill(app))]
        )
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        app.state.db.dispose()


app = FastAPI(lifespan=lifespan)


@app.get("/history/{symbol}")
async def history(symbol: str, minutes: Literal["1", "5", "15"] = "1"):
    now = int(time.time())
    universe = universe_for(app.state)
    for i, instrument in enumerate(universe):
        if instrument[0] == symbol:
            bars = demo(i, now) if FEED == "demo" else app.state.history.get(symbol, [])
            if not bars or (FEED != "angel" and not contiguous(bars)):
                raise HTTPException(503, "History incomplete")
            series = (
                angel.history_frames(bars, int(minutes))
                if FEED == "angel"
                else resample(bars, int(minutes))
            )
            return dict(
                source=FEED,
                symbol=symbol,
                minutes=int(minutes),
                fresh=0 <= now - bars[-1].end < 75,
                candles=series,
            )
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
