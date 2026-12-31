import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from scanner import api, providers
from scanner.engine import scan
from scanner.providers import UNIVERSE, Binance, aggregate, demo
from scanner.timeframes import resample

NOW = 1800000000


def test_windows():
    bars = demo(0, NOW + 120)
    result = resample(bars, 15)
    assert result[-1].end == NOW
    window = bars[-17:-2]
    assert result[-1].open == window[0].open
    assert result[-1].close == window[-1].close
    assert result[-1].high == max(b.high for b in window)
    assert result[-1].low == min(b.low for b in window)
    assert result[-1].volume == sum(b.volume for b in window)
    with pytest.raises(ValueError):
        resample(bars[:10] + bars[11:], 5)


@pytest.mark.parametrize("side", [-1, 1])
def test_alignment(side):
    bars = [
        aggregate(NOW + (t - 359) * 60, [(400 + t * side, 1000)]) for t in range(360)
    ]
    row = scan(UNIVERSE[0], bars, NOW)
    assert row["checks"]["alignment"] and row["trade"]
    assert not scan(UNIVERSE[0], bars, NOW, "binance").get("trade")
    bars.append(aggregate(NOW + 60, [(400 + 330 * side, 1600)]))
    conflict = scan(UNIVERSE[0], bars, NOW + 60)
    assert conflict["status"] == "Trend conflict" and not conflict["trade"]


def test_backfill_and_stream(monkeypatch):
    def respond(request):
        assert request.method == "GET"
        assert request.url.params["endTime"] == "179999"
        return httpx.Response(
            200,
            json=[
                [start, "3", "5", "1", "4", "9", start + 59999]
                for start in range(0, 240000, 60000)
            ],
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: client)
    bars = asyncio.run(Binance().history("BTCUSDT", 181))
    assert [b.end for b in bars] == [60, 120, 180]

    class Socket:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def recv(self):
            return json.dumps(
                {
                    "data": {
                        "k": dict(
                            s="BTCUSDT",
                            x=True,
                            T=239999,
                            o="3",
                            h="5",
                            l="1",
                            c="4",
                            v="9",
                        )
                    }
                }
            )

    monkeypatch.setattr(providers, "connect", lambda *a, **kw: Socket())
    received = []

    def publish(symbol, bar):
        assert symbol == "BTCUSDT"
        received.append(bar)
        raise EOFError

    with pytest.raises(EOFError):
        asyncio.run(Binance().stream(publish))
    assert api.merge_history(received, bars) == bars + received
    with pytest.raises(ValueError):
        api.merge_history(received, bars[:-1])


def test_history_api(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "FEED", "demo")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str(tmp_path / "market.db"))
    with TestClient(api.app) as client:
        response = client.get("/history/BTCUSDT?minutes=5").json()
        assert response["fresh"] and response["source"] == "demo"
        assert len(response["candles"]) in (99, 100)
        assert client.get("/history/XYZ").status_code == 404
        assert client.get("/history/BTCUSDT?minutes=7").status_code == 422
