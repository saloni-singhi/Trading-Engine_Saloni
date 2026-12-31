import asyncio
import json
import logging
import os
import time
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from sqlalchemy import create_engine, text
from websockets.exceptions import WebSocketException

from . import live
from .engine import scan
from .providers import UNIVERSE, Binance, demo

FEED = os.getenv("FEED", "demo")
if FEED not in ("demo", "binance", "live"):
    raise ValueError("Unknown FEED")


async def ingest(app):
    history = app.state.history

    def publish(symbol, bar):
        series = history.setdefault(symbol, [])
        if not series or bar.end > series[-1].end:
            series.append(bar)
            del series[:-100]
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


def snapshot(app, now):
    if FEED == "live":
        return app.state.scanner.snapshot(now)
    rows = []
    for i, instrument in enumerate(UNIVERSE if FEED == "demo" else UNIVERSE[:3]):
        bars = (
            demo(i, now) if FEED == "demo" else app.state.history.get(instrument[0], [])
        )
        rows.append(scan(instrument, bars, now, FEED))
    rows.sort(key=lambda row: row["score"] or 0, reverse=True)
    return {"feed": FEED, "connection": app.state.connection, "now": now, "rows": rows}


async def refresh(app):
    while True:
        data = snapshot(app, int(time.time()))
        with app.state.db.begin() as conn:
            for row in data["rows"]:
                if row.get("time"):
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
        for statement in (
            (Path(__file__).parents[1] / "migrations/002.sql").read_text().split(";")
        ):
            if statement.strip():
                conn.exec_driver_sql(statement)
    if FEED == "live":
        app.state.scanner = live.Scanner(app.state.db, live.settings())
    app.state.history = {}
    app.state.connection = "Simulated" if FEED == "demo" else "Connecting"
    app.state.data = snapshot(app, int(time.time()))
    tasks = [asyncio.create_task(refresh(app))]
    if FEED == "live":
        tasks.append(asyncio.create_task(app.state.scanner.run()))
    if FEED == "binance":
        tasks.append(asyncio.create_task(ingest(app)))
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        app.state.db.dispose()


app = FastAPI(lifespan=lifespan)


@app.get("/signals")
def signals(limit: int = 100):
    return live.history(app.state.db, min(500, max(1, limit)))


@app.get("/events")
def events(signal_id: str):
    with app.state.db.connect() as conn:
        return [
            dict(r)
            for r in conn.execute(
                text(
                    "SELECT observed,status,price FROM crypto_events WHERE signal_id=:id ORDER BY seq"
                ),
                {"id": signal_id},
            ).mappings()
        ]


@app.get("/health")
def health():
    data = app.state.data
    if FEED == "live":
        now = time.time()
        return {
            "feed": FEED,
            "exchange": data["venue"],
            "transport": data["transport"],
            "connection": data["connection"],
            "fresh": bool(
                data["lastUpdate"]
                and now - data["lastUpdate"] < 15
                and now - data["now"] < 10
            ),
            "last_update": data["lastUpdate"],
            "scanned": data["scanned"],
        }
    return {
        "feed": FEED,
        "fresh": time.time() - app.state.data["now"] < 10,
        "connection": app.state.connection,
    }


@app.get("/scan")
def current():
    if time.time() - app.state.data["now"] >= 10:
        from fastapi import HTTPException

        raise HTTPException(503, "Scanner stalled")
    return app.state.data


@app.websocket("/stream")
async def stream(socket: WebSocket):
    await socket.accept()
    with suppress(WebSocketDisconnect):
        while time.time() - app.state.data["now"] < 10:
            await socket.send_json(current())
            await asyncio.sleep(3)
