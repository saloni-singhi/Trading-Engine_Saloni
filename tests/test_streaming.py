import asyncio
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_crypto import CFG, NOW, bundle, database, quote, series

from scanner import live, streaming
from scanner.markets import Settings
from scanner.opportunities import evaluate
from scanner.streaming import Events


def setup_scanner():
    sc = live.Scanner(database(), CFG)
    sc.reset("bybit", "Connecting")
    sc.update([quote()], NOW)
    sc.data["AAAUSDT"] = bundle()
    sc.snapshot(NOW)
    return sc


def book(seq, stamp, price):
    return {
        "topic": "orderbook.1.AAAUSDT",
        "ts": stamp * 1000,
        "data": {
            "seq": seq,
            "s": "AAAUSDT",
            "b": [[price - 0.01, 20]],
            "a": [[price + 0.01, 20]],
        },
    }


def test_spot_short_rejected():
    assert evaluate("bybit", quote(), "Swing", bundle(-1), NOW, CFG) is None
    assert (
        evaluate(
            "bybit", quote(), "Swing", bundle(-1), NOW, Settings(market="perpetual")
        )["direction"]
        == "SHORT"
    )


def test_stream_lifecycle_within_dashboard_interval():
    sc = setup_scanner()
    events = Events(sc, "bybit", sc.symbols)
    assert sc.snapshot(NOW)["transport"] == "POLLING"
    events.receive(book(1, NOW + 1, 99.95), NOW + 1)
    assert all(s["status"] == "Entry triggered" for s in sc.open.values())
    events.receive(book(1, NOW + 1.2, 97), NOW + 1.2)
    events.receive(book(2, NOW + 0.5, 97), NOW + 1.3)
    assert all(s["status"] == "Entry triggered" for s in sc.open.values())
    events.receive(book(3, NOW + 1.5, 102.2), NOW + 1.5)
    assert all(s["status"] == "Target 1 reached" for s in sc.open.values())
    assert sc.snapshot(NOW + 2)["transport"] == "STREAMING"
    events.receive(book(4, NOW + 2.1, 99), NOW + 2.1)
    assert not sc.open
    assert all(s["status"] == "Stop-loss triggered" for s in live.history(sc.db))


def test_interruption_and_stale_data():
    sc = setup_scanner()
    events = Events(sc, "bybit", sc.symbols)
    events.receive(book(1, NOW + 1, 99.95), NOW + 1)
    sc.disconnect("Lost connection")
    assert all(
        s["status"] == "Uncertain" and s["uncertain"] for s in live.history(sc.db)
    )
    assert sc.snapshot(NOW + 2)["transport"] == "POLLING"
    sc = setup_scanner()
    stale = sc.snapshot(NOW + 16)
    assert stale["transport"] == "STALE" and not stale["rows"][0]["signals"]
    assert all(s["status"] == "Invalidated" for s in live.history(sc.db))


def test_binance_close_only_and_gap():
    sc = setup_scanner()
    sc.cache["AAAUSDT"] = {1: series(1)}
    events = Events(sc, "binance", sc.symbols)
    candle = {
        "i": "1m",
        "x": False,
        "t": NOW * 1000,
        "T": (NOW + 60) * 1000 - 1,
        "o": 100,
        "h": 104,
        "l": 98,
        "c": 101,
        "v": 22,
    }
    msg = {"s": "AAAUSDT", "k": candle}
    events.receive(msg, NOW + 59)
    assert sc.cache["AAAUSDT"][1][-1].end == NOW
    candle["x"] = True
    events.receive(msg, NOW + 60)
    events.receive(msg, NOW + 61)
    assert len(sc.cache["AAAUSDT"][1]) == 61
    candle.update(t=(NOW + 120) * 1000, T=(NOW + 180) * 1000 - 1)
    events.receive(msg, NOW + 180)
    assert len(sc.cache["AAAUSDT"][1]) == 61


def test_kraken_bbo_and_partial():
    receiver = Mock()
    events = Events(receiver, "kraken", ["XBTUSD"])
    events.receive(
        {
            "channel": "ticker",
            "data": [
                {
                    "symbol": "BTC/USD",
                    "bid": 10,
                    "bid_qty": 20,
                    "ask": 11,
                    "ask_qty": 10,
                }
            ],
        },
        NOW,
    )
    receiver.observe.assert_called_once_with(
        "XBTUSD", "book", NOW, [10, 20, 11, 10], NOW
    )
    import datetime

    def tick(t):
        return {
            "channel": "ohlc",
            "data": [
                {
                    "symbol": "BTC/USD",
                    "interval_begin": datetime.datetime.fromtimestamp(
                        t, datetime.UTC
                    ).isoformat(),
                    "open": 1,
                    "high": 2,
                    "low": 1,
                    "close": 2,
                    "volume": 15,
                }
            ],
        }

    events.receive(tick(NOW), NOW)
    receiver.closed.assert_not_called()
    events.receive(tick(NOW + 60), NOW + 60)
    assert receiver.closed.call_args.args[1].end == NOW + 60


def test_reconnect(monkeypatch):
    scanner = Mock()
    scanner.tracked.return_value = ["AAAUSDT"]
    provider = SimpleNamespace(name="bybit", perp=False)
    calls = []

    async def listen(url, messages, events):
        calls.append(url)
        if len(calls) == 1:
            raise ConnectionError
        await asyncio.Event().wait()

    monkeypatch.setattr(streaming, "listen", listen)

    async def run():
        job = asyncio.create_task(streaming.stream(scanner, provider))
        try:
            async with asyncio.timeout(4):
                while len(calls) < 2:
                    await asyncio.sleep(0.05)
            scanner.disconnect.assert_called_once()
        finally:
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)

    asyncio.run(run())


@pytest.mark.parametrize(
    "name,perp,count",
    [
        ("binance", False, 1),
        ("binance", True, 2),
        ("kraken", False, 1),
        ("bybit", True, 1),
    ],
)
def test_public_routes(name, perp, count):
    routes = streaming.routes(
        SimpleNamespace(name=name, perp=perp),
        ["TEST" + str(i) + "USDT" for i in range(50)],
    )
    assert len(routes) == count
    for url, messages in routes:
        assert url.startswith("wss://") and "private" not in url
        if name == "bybit":
            assert all(len(m["args"]) <= 10 for m in messages)


def test_requested_universe_and_quote_units():
    cfg = Settings(symbols="BTC,ETH,SOL", top=3)
    assert cfg.wants("kraken", "XBTUSD")
    assert cfg.wants("bybit", "SOLUSDT")
    assert not cfg.wants("binance", "DOGEUSDT")
    assert not cfg.wants("kraken", "ETHUSDT")


def test_trade_and_quote_ordering_same_millisecond():
    sc = setup_scanner()
    events = Events(sc, "bybit", sc.symbols)
    events.receive(
        {
            "topic": "publicTrade.AAAUSDT",
            "data": [{"s": "AAAUSDT", "T": (NOW + 1) * 1000, "p": "99.95"}],
        },
        NOW + 1,
    )
    events.receive(book(1, NOW + 1, 99.95), NOW + 1)
    assert sc.best("AAAUSDT", NOW + 1)[0].price == 99.95
    events.receive(book(2, NOW + 1, 97), NOW + 1)
    assert all(s["status"] == "Stop-loss triggered" for s in live.history(sc.db))


def test_no_implicit_cross_venue_verification(monkeypatch):
    from scanner import verify

    monkeypatch.setattr(verify.time, "time", lambda: NOW)
    sc = setup_scanner()
    snapshot = sc.snapshot(NOW)
    assert not verify.inspect(snapshot, "kraken", False)
    assert not verify.inspect(snapshot, "bybit", True)
    assert verify.inspect(snapshot, "bybit", False)
    snapshot["feed"] = "demo"
    with pytest.raises(ValueError):
        verify.inspect(snapshot, "bybit", False)


def test_event_price_is_executable_side():
    from sqlalchemy import text

    sc = setup_scanner()
    events = Events(sc, "bybit", sc.symbols)
    events.receive(book(1, NOW + 1, 99.95), NOW + 1)
    events.receive(book(2, NOW + 2, 97), NOW + 2)
    with sc.db.connect() as conn:
        result = dict(
            conn.execute(text("SELECT status,price FROM crypto_events")).all()
        )
    assert result["Entry triggered"] == pytest.approx(99.96)
    assert result["Stop-loss triggered"] == pytest.approx(96.99)
