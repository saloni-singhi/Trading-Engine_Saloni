import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from scanner import api
from scanner.engine import scan
from scanner.providers import UNIVERSE, aggregate, closed_bar, demo
from scanner.risk import Limits, plan
from scanner.strategies import breakout, indicators, momentum, pullback

NOW = 1800000000


def test_normalization():
    k = {"T": 59999, "o": "5", "h": "7", "l": "4", "c": "6", "v": "10", "x": False}
    assert closed_bar(k) is None
    k["x"] = True
    assert closed_bar(k) == aggregate(60, [(5, 1), (4, 2), (7, 3), (6, 4)])
    with pytest.raises(ValueError):
        closed_bar(dict(k, h=3))


@pytest.mark.parametrize("side", [1, -1])
def test_strategies(side):
    bars = [aggregate(t * 60, [(100 + t * side, 1000)]) for t in range(60)]
    stats = indicators(bars)
    assert stats["atr"] == 1
    assert stats["rsi"] == (100 if side == 1 else 0)
    assert momentum(bars, stats) == side
    assert breakout(bars, stats) == 0
    bars[-1].volume = 1500
    assert breakout(bars, indicators(bars)) == side
    assert pullback(bars, stats) == 0
    bars[-1] = aggregate(3540, [(stats["fast"], 500), (bars[-1].close, 500)])
    assert pullback(bars, stats) == side


def test_risk():
    t = plan(100, 1, -1, 10, 1, 0.0002)
    assert t["stop"] == 102 and t["targets"] == [98, 96, 94]
    assert t["loss"] <= 2500 and t["quantity"] % 10 == 0
    assert t["rr"] == pytest.approx(5.92 / 2.08)
    assert plan(100, 1, 1, 10, 1, 0.0002, Limits(equity=100)) is None
    assert plan(100, 0.01, 1, 10, 1, 0.0002) is None


def test_gates():
    bars = [aggregate(NOW + (t - 359) * 60, [(100 + t, 1000)]) for t in range(360)]

    def check(series=bars, now=NOW, **options):
        return scan(UNIVERSE[0], series, now, **options)

    assert check()["trade"]["entry"] == 459
    for row in [
        check(now=NOW + 75),
        check(now=NOW - 1),
        check([]),
        check(bars[:25] + bars[26:] + [aggregate(NOW + 60, [(160, 1000)])], NOW + 60),
        check(spread=0.01),
        check(eligible=False),
        check(source="binance"),
    ]:
        assert row["score"] is None and not row.get("trade")


def test_repeatable():
    assert demo(1, NOW)[1:] == demo(1, NOW + 60)[:-1]


def test_api(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str(tmp_path / "test.db"))
    monkeypatch.setattr(api, "FEED", "demo")
    for _ in range(2):
        with TestClient(api.app) as client:
            assert client.get("/health").json()["fresh"]
            with client.websocket_connect("/stream") as ws:
                data = ws.receive_json()
                assert data["feed"] == "demo" and len(data["rows"]) == 7
            with api.app.state.db.connect() as db:
                assert (
                    db.scalar(
                        text("SELECT count(*) FROM scans WHERE candle_end=:t"),
                        {"t": data["rows"][0]["time"]},
                    )
                    == 7
                )
