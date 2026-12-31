import asyncio
import time
from email.utils import formatdate
from pathlib import Path

import httpx
import pytest
from sqlalchemy import create_engine, text

from scanner import live
from scanner.markets import Exchange, Quote, RateLimited, Settings, parse_history
from scanner.opportunities import (
    STYLES,
    advance,
    evaluate,
    frames,
    group,
    retest,
    rsi_momentum,
    volume_breakout,
    vwap,
    vwap_retest,
)
from scanner.providers import Bar
from scanner.strategies import ema, indicators, pullback

NOW = 1800057600
NOW -= NOW % 86400
CFG = Settings()


def quote(price=100, t=NOW, **changes):
    values = {
        "symbol": "AAAUSDT",
        "price": price,
        "bid": price - 0.01,
        "ask": price + 0.01,
        "depth": 1000,
        "turnover": 2e6,
        "volume": 30000,
        "stamp": t,
    }
    return Quote(**(values | changes))


def series(m, side=1, n=60):
    out = []
    for offset in range(-n + 1, 1):
        p = 100 + side * offset * 0.1
        out.append(
            Bar(
                end=NOW + offset * m * 60,
                open=p - 0.05 * side,
                close=p,
                high=p + 0.5,
                low=p - 0.5,
                volume=150 if offset == 0 else 100,
            )
        )
    return out


def bundle(side=1):
    return {
        m: (b, indicators(b))
        for m in (1, 3, 5, 15, 30, 60, 240, 1440)
        if (b := series(m, side))
    }


def database():
    db = create_engine("sqlite://")
    with db.begin() as conn:
        for statement in (
            (Path(__file__).parents[1] / "migrations/002.sql").read_text().split(";")
        ):
            if statement.strip():
                conn.exec_driver_sql(statement)
    return db


@pytest.mark.parametrize("venue", ["binance", "kraken", "bybit"])
def test_history(venue):
    def candle(t):
        return [
            t if venue == "kraken" else t * 1000,
            "1",
            "3",
            "1",
            "2",
            "10",
            10 if venue == "kraken" else (t + 60) * 1000 - 1,
        ]

    rows = [candle(NOW - i * 60) for i in (0, 1, 2, 4)]
    closed = parse_history(rows, venue, 1, NOW + 5)
    assert [b.end for b in closed] == [NOW - 60, NOW]
    assert closed[-1].volume == 10
    assert not parse_history(rows[2:], venue, 1, NOW)
    with pytest.raises(ValueError):
        parse_history([candle(NOW - 59)], venue, 1, NOW)


@pytest.mark.parametrize("side", [1, -1])
def test_rules_and_indicators(side):
    bars = series(1, side)
    stats = indicators(bars)
    assert stats["rsi"] == (100 if side == 1 else 0)
    assert stats["atr"] == 1
    assert ema([2, 4, 6], 3) == 4.5
    assert vwap(bars) == pytest.approx(100 - 1900 * side / 2050)
    assert rsi_momentum(bars, stats, CFG) == side
    assert pullback(bars, stats) == side
    if side == 1:
        bars[-1].low = 98
    else:
        bars[-1].high = 102
    assert vwap_retest(bars) == side
    assert retest(bars) == 0
    bars[-1].close += side
    bars[-1].high += 1
    bars[-1].low -= 1
    assert volume_breakout(bars, stats, CFG) == side
    assert volume_breakout(bars, stats, Settings(breakout_volume=2)) == 0
    bars[-2] = bars[-1]
    assert retest(bars) == side


@pytest.mark.parametrize("side", [1, -1])
@pytest.mark.parametrize("style", STYLES)
def test_math_and_lifecycle(side, style):
    s = evaluate(
        "bybit",
        quote(),
        style,
        bundle(side),
        NOW,
        Settings(market="perpetual") if side == -1 else CFG,
    )
    assert s["side"] == side and s["score"] == 100
    assert s["stop"] == 100 - side * 2
    assert s["targets"] == [100 + side * i for i in (2, 4, 6)]
    assert s["rr"] == pytest.approx((6 - s["cost"]) / (2 + s["cost"]))
    assert advance(s, quote(), NOW, CFG) == []
    for i, (move, result) in enumerate(
        [
            (-0.05, "Entry triggered"),
            (0.5, "Active"),
            (2.1, "Target 1 reached"),
            (4.1, "Target 2 reached"),
            (6.1, "Target 3 reached"),
        ],
        1,
    ):
        assert advance(s, quote(100 + side * move, NOW + i), NOW + i, CFG) == [result]
    assert advance(s, quote(100, NOW + 7), NOW + 7, CFG) == []


def test_blockers_and_terminal():
    for q in [
        quote(depth=1),
        quote(t=NOW - 20),
        quote(bid=90),
        quote(turnover=5),
        quote(ask=99),
    ]:
        assert evaluate("bybit", q, "Scalping", bundle(), NOW, CFG) is None
    assert (
        evaluate("bybit", quote(), "Swing", bundle(), NOW, Settings(min_rr=5)) is None
    )
    data = bundle()
    data[3] = bundle(-1)[3]
    assert not evaluate("bybit", quote(), "Scalping", data, NOW, CFG)
    data.pop(3)
    assert not evaluate("bybit", quote(), "Scalping", data, NOW, CFG)

    def new():
        return evaluate("bybit", quote(), "Scalping", bundle(), NOW, CFG)

    assert advance(new(), None, NOW + 180, CFG) == ["Expired"]
    assert advance(new(), quote(97, NOW + 1), NOW + 1, CFG) == ["Invalidated"]
    s = new()
    advance(s, quote(99.95, NOW + 1), NOW + 1, CFG)
    assert advance(s, quote(97, NOW + 2), NOW + 2, CFG) == ["Stop-loss triggered"]
    weak = bundle()
    weak[1][1]["volume"] = 0.8
    s = evaluate("bybit", quote(), "Scalping", weak, NOW, Settings(min_score=90))
    assert s["status"] == "Watchlist"
    assert not advance(s, quote(99.95, NOW + 1), NOW + 1, CFG)


def test_rank_dedupe_restart_and_isolation():
    db = database()
    sc = live.Scanner(db, CFG)
    sc.reset("bybit", "Connecting")
    many = [quote(symbol=str(i)) for i in range(55)]
    sc.update(many, NOW)
    assert len(sc.symbols) == 50
    sc.reset("bybit", "Connecting")
    sc.update([quote()], NOW)
    sc.data["AAAUSDT"] = bundle()
    assert len(sc.snapshot(NOW)["rows"][0]["signals"]) == 3
    sc.snapshot(NOW)
    assert len(live.history(db)) == 3
    assert len(live.Scanner(db, CFG).open) == 3
    sc.reset("binance", "Connecting")
    sc.update([quote(99.95, NOW + 1)], NOW + 1)
    sc.snapshot(NOW + 1)
    assert all(s["status"] == "Awaiting entry" for s in live.history(db))
    sc.reset("bybit", "Connecting")
    sc.update([quote(99.95, NOW + 2)], NOW + 2)
    sc.data["AAAUSDT"] = bundle()
    sc.snapshot(NOW + 2)
    assert all(s["status"] == "Entry triggered" for s in live.history(db))
    with db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM crypto_events")) == 6


def test_aggregation():
    bars = series(1)
    assert len(group(bars, 1, 3)) == 20
    assert len(group(bars[:-1], 1, 3)) == 19
    assert len(group(bars[:1] + bars[2:], 1, 3)) == 19
    assert set(
        frames({1: series(1, n=450), 30: series(30, n=400), 1440: series(1440)})
    ) == {1, 3, 5, 15, 30, 60, 240, 1440}


@pytest.mark.parametrize(
    "name,market",
    [
        ("bybit", "spot"),
        ("bybit", "perpetual"),
        ("binance", "spot"),
        ("binance", "perpetual"),
        ("kraken", "spot"),
    ],
)
def test_adapters(name, market):
    stamp = int(time.time() * 1000)
    tick = {
        "symbol": "AAAUSDT",
        "bidPrice": "99.99",
        "askPrice": "100.01",
        "bidQty": "50",
        "askQty": "40",
        "lastPrice": "100",
        "volume": "30000",
        "quoteVolume": "3000000",
        "closeTime": stamp,
    }

    def respond(req):
        assert req.method == "GET"
        path = req.url.path.split("/")[-1]
        info = {
            "symbol": "AAAUSDT",
            "status": "TRADING",
            "quoteAsset": "USDT",
            "isSpotTradingAllowed": True,
            "contractType": "PERPETUAL",
        }
        if name == "bybit":
            item = (
                {
                    "symbol": "AAAUSDT",
                    "status": "Trading",
                    "quoteCoin": "USDT",
                    "contractType": "LinearPerpetual",
                }
                if path == "instruments-info"
                else {
                    "symbol": "AAAUSDT",
                    "bid1Price": "99.99",
                    "ask1Price": "100.01",
                    "bid1Size": "50",
                    "ask1Size": "40",
                    "lastPrice": "100",
                    "turnover24h": "3000000",
                    "volume24h": "30000",
                    "fundingRate": ".001",
                    "openInterest": "100",
                }
            )
            payload = {"retCode": 0, "time": stamp, "result": {"list": [item]}}
        elif name == "kraken":
            item = (
                {"status": "online", "quote": "ZUSD", "altname": "AAAUSD"}
                if path == "AssetPairs"
                else {
                    "a": ["100.01", 1, 40],
                    "b": ["99.99", 1, 50],
                    "c": ["100"],
                    "v": [0, 30000],
                    "p": [0, 100],
                }
            )
            payload = {"error": [], "result": {"AAAZUSD": item}}
        else:
            payload = {
                "exchangeInfo": {"symbols": [info]},
                "24hr": [tick],
                "bookTicker": [tick],
                "premiumIndex": [{"symbol": "AAAUSDT", "lastFundingRate": ".001"}],
            }[path]
        return httpx.Response(
            200, json=payload, headers={"Date": formatdate(usegmt=True)}
        )

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            (q,) = await Exchange(name, Settings(market=market), client).quotes()
            assert q.eligible(time.time(), CFG)
            assert q.price == 100 and q.depth == pytest.approx(4000.4)
            if market == "perpetual":
                assert q.funding == 0.001

    asyncio.run(run())


def test_recovery(monkeypatch):
    seen = []

    async def prices(self, provider):
        seen.append(provider.name)
        if provider.name == "bybit":
            self.data["old"] = {}
            raise RateLimited(120)
        assert not self.data
        self.update([quote(t=time.time())], time.time())
        await asyncio.Event().wait()

    async def load(self, provider):
        await asyncio.Event().wait()

    monkeypatch.setattr(live.Scanner, "prices", prices)
    monkeypatch.setattr(live.Scanner, "load", load)

    async def run():
        sc = live.Scanner(database(), CFG)
        task = asyncio.create_task(sc.run())
        try:
            for _ in range(100):
                if sc.quotes:
                    break
                await asyncio.sleep(0.01)
            assert seen == ["bybit", "binance"] and sc.quotes
            assert sc.retry["bybit"] > time.time() + 100
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    asyncio.run(run())


def test_entry_rechecks_costs_and_trail_never_widens():
    s = evaluate("bybit", quote(), "Scalping", bundle(), NOW, CFG)
    assert advance(s, quote(99.95, NOW + 1), NOW + 1, Settings(fees=0.01)) == [
        "Invalidated"
    ]
    s = evaluate("bybit", quote(), "Scalping", bundle(), NOW, CFG)
    advance(s, quote(99.95, NOW + 1), NOW + 1, CFG)
    assert advance(s, quote(103, NOW + 2), NOW + 2, CFG) == [
        "Active",
        "Target 1 reached",
    ]
    previous = s["trailing"]
    advance(s, quote(102, NOW + 3), NOW + 3, CFG)
    assert s["trailing"] == previous
    assert advance(s, quote(100, NOW + 4), NOW + 4, CFG) == ["Stop-loss triggered"]


@pytest.mark.parametrize("venue", ["bybit", "binance", "kraken"])
def test_http_candles(venue):
    def reply(request):
        end = int(time.time()) // 60 * 60
        if venue == "kraken":
            payload = {
                "error": [],
                "result": {"AAA": [[end - 60, 1, 3, 1, 2, 2, 10, 15]], "last": end},
            }
        elif venue == "binance":
            payload = [[(end - 60) * 1000, 1, 3, 1, 2, 10, end * 1000 - 1]]
        else:
            payload = {
                "retCode": 0,
                "time": end * 1000,
                "result": {"list": [[(end - 60) * 1000, 1, 3, 1, 2, 10]]},
            }
        return httpx.Response(
            200, json=payload, headers={"Date": formatdate(usegmt=True)}
        )

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
            bars = await Exchange(venue, CFG, client).history("AAA", 1)
            assert len(bars) == 1 and bars[0].volume == 10 and bars[0].close == 2

    asyncio.run(run())


def test_limits():
    assert Settings(market="perpetual").venues() == ["bybit", "binance"]
    with pytest.raises(ValueError):
        Settings(providers="kraken", market="perpetual").venues()

    async def run():
        transport = httpx.MockTransport(
            lambda req: httpx.Response(429, headers={"Retry-After": "120"})
        )
        async with httpx.AsyncClient(transport=transport) as client:
            with pytest.raises(RateLimited) as error:
                await Exchange("bybit", CFG, client).quotes()
            assert error.value.delay == 120

    asyncio.run(run())


def test_signal_api_and_websocket(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from scanner import api

    monkeypatch.setattr(api, "FEED", "live")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str(tmp_path / "live.db"))
    monkeypatch.setattr(live, "settings", lambda: CFG)
    # Inject data before the initial snapshot, with no provider network access.
    real = live.Scanner

    class Fixture(real):
        def __init__(self, *args):
            super().__init__(*args)
            self.reset("bybit", "Fixture")
            now = int(time.time())
            self.update([quote(t=now)], now)
            data = bundle()
            for minutes, (bars, _) in data.items():
                for bar in bars:
                    bar.end += now // (minutes * 60) * minutes * 60 - NOW
            self.data["AAAUSDT"] = data

        async def run(self):
            await asyncio.Event().wait()

    monkeypatch.setattr(live, "Scanner", Fixture)
    with TestClient(api.app) as client:
        with client.websocket_connect("/stream") as ws:
            data = ws.receive_json()
            assert data["venue"] == "bybit" and data["scanned"] == 1
            assert len(data["rows"][0]["signals"]) == 3
        assert client.get("/health").json()["fresh"]
        signals = client.get("/signals").json()
        assert len(signals) == 3
        events = client.get("/events", params={"signal_id": signals[0]["id"]}).json()
        assert [e["status"] for e in events] == ["Awaiting entry"]
