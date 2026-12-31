import asyncio
import json
from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient

from scanner import api, discovery, filters, horizons
from scanner.angel import IST, parse_bars
from scanner.providers import demo
from scanner.timeframes import resample


def stamp(s):
    return int(datetime.fromisoformat(s).replace(tzinfo=IST).timestamp())


def master():
    return [
        {
            "exch_seg": exchange,
            "name": name,
            "instrumenttype": kind,
            "symbol": name + month + suffix,
            "expiry": "15" + month + "2099",
            "token": str(index * 10 + number),
            "strike": "2400000.000000",
        }
        for index, (exchange, name, kind, suffix) in enumerate(
            [
                ("NFO", "NIFTY", "FUTIDX", "FUT"),
                ("NFO", "NIFTY", "OPTIDX", "CE"),
                ("MCX", "GOLD", "FUTCOM", "FUT"),
            ]
        )
        for number, month in enumerate(["JAN", "FEB"])
    ]


def test_discover_and_roll(tmp_path, monkeypatch):
    rules = ["NFO:NIFTY:FUT", "NFO:NIFTY:CE:2400000", "MCX:GOLD:FUT"]
    path = tmp_path / "master.json"
    path.write_text(json.dumps(master()))
    monkeypatch.setenv("ANGEL_ROOTS", ",".join(rules))
    monkeypatch.setenv("ANGEL_MASTER_FILE", str(path))
    monkeypatch.setenv("ROLL_DAYS", "1")
    before = asyncio.run(discovery.resolve(date(2099, 1, 13)))
    after = asyncio.run(discovery.resolve(date(2099, 1, 14)))
    assert [c.symbol for c in before] == ["NIFTYJANFUT", "NIFTYJANCE", "GOLDJANFUT"]
    assert [c.token for c in after] == ["1", "11", "21"]
    with pytest.raises(ValueError):
        discovery.select(master(), rules, date(2099, 2, 15), 0)
    with pytest.raises(ValueError):
        discovery.select(master() + master(), rules, date(2099, 1, 1), 0)


def test_binance_discovery():
    info = [
        {
            "symbol": s,
            "quoteAsset": "USDT",
            "isSpotTradingAllowed": True,
            "status": status,
        }
        for s, status in [("AUSDT", "TRADING"), ("BUSDT", "TRADING"), ("CUSDT", "HALT")]
    ]
    ticker = [
        {"symbol": s, "quoteVolume": v}
        for s, v in [("AUSDT", "10"), ("BUSDT", "11"), ("CUSDT", "100")]
    ]
    assert [r[0] for r in discovery.rank_spot(info, ticker, 3, 11)] == ["BUSDT"]
    with pytest.raises(ValueError):
        discovery.rank_spot(info, ticker, 3, 12)


def test_market_boundaries(monkeypatch):
    at = lambda t: stamp("2026-05-04T" + t)
    monkeypatch.setattr(filters, "HOLIDAYS", set())
    assert not filters.session("NFO", at("09:14"))
    assert filters.session("NFO", at("09:15"))
    assert not filters.session("NFO", at("15:30"))
    assert filters.session("MCX", at("16:00"))
    assert not filters.session("MCX", at("23:30"))
    assert not filters.session("NFO", stamp("2026-05-03T10:00"))
    monkeypatch.setattr(filters, "HOLIDAYS", {date(2026, 5, 4)})
    assert not filters.session("NFO", at("11:30"))
    assert filters.session("Crypto", at("11:30"))


def test_volume_filters(monkeypatch):
    now = stamp("2026-05-04T12:00")
    bars = demo(0, now)
    assert filters.screening("Crypto", bars, now) == "Passed"
    bars[-1].volume = 100
    assert filters.screening("Crypto", bars, now) == "Low liquidity"
    bars[-1].volume = 1300
    monkeypatch.setenv("MIN_VOLUME_CRYPTO", "1500")
    assert filters.screening("Crypto", bars, now) == "Low liquidity"
    assert filters.screening("Crypto", bars, now + 80) == "Waiting for fresh history"


def test_history_and_mode_gates(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str(tmp_path / "scanner.db"))
    monkeypatch.setenv("MIN_VOLUME_CRYPTO", "99999")
    monkeypatch.setattr(api, "FEED", "demo")
    with TestClient(api.app) as client:
        data = client.get("/scan").json()
        crypto = next(r for r in data["rows"] if r["symbol"] == "BTCUSDT")
        assert crypto["status"] == "Low liquidity" and not crypto.get("trade")
        assert set(crypto["modes"]) == {"Intraday", "Swing"}
        assert "Incomplete" not in crypto["modes"].values()
        for minutes in [30, 60, 240, 1440, 10080]:
            response = client.get(f"/history/BTCUSDT?minutes={minutes}").json()
            assert response["fresh"]
            assert response["candles"][-1]["end"] <= data["now"] + 3


def test_consistent_demo():
    now = stamp("2026-05-04T12:00")
    for m in (30, 60, 240):
        synthetic = horizons.synthetic(0, m, horizons.boundary(now, m))
        actual = resample(demo(0, now), m)
        assert synthetic[-1].model_dump() == pytest.approx(actual[-1].model_dump())


def test_ist_windows():
    now = stamp("2026-05-04T13:15")
    half = parse_bars(
        [
            [datetime.fromtimestamp(now - 1800 * i, IST).isoformat(), 1, 2, 1, 2, 15]
            for i in range(9)
        ],
        now,
        30,
    )
    frames = horizons.indian_frames(half, [], "NFO", now)
    assert len(frames[60]) == 4 and frames[240][0].volume == 120
    assert not horizons.indian_frames(half[1:], [], "NFO", now)[240]
    assert not parse_bars([["2026-05-04T00:00", 1, 2, 1, 2, 15]], now, 1440)
    assert horizons.modes({})["Swing"] == "Incomplete"


def test_supervisor_clears_previous_contract(monkeypatch):
    from contextlib import suppress
    from types import SimpleNamespace

    state = SimpleNamespace(
        contracts=[], history={}, extended={}, history_status={}, quotes={}
    )
    today = date(2099, 1, 10)
    rules = ["MCX:GOLD:FUT"]

    async def resolve(_):
        return discovery.select(master(), rules, today, 0)

    monkeypatch.setattr(discovery, "resolve", resolve)
    monkeypatch.delenv("ANGEL_API_KEY", raising=False)

    async def run():
        nonlocal today
        for expected in ("GOLDJANFUT", "GOLDFEBFUT"):
            job = asyncio.create_task(discovery.supervise(state))
            await asyncio.sleep(0)
            assert state.contracts[0].symbol == expected
            assert not state.history and not state.extended and not state.quotes
            state.history[expected] = [1]
            state.extended[expected] = {30: [1]}
            state.quotes[expected] = 1
            job.cancel()
            with suppress(asyncio.CancelledError):
                await job
            today = date(2099, 1, 15)

    asyncio.run(run())
