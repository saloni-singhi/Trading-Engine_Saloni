import asyncio
import json
import time
from datetime import datetime
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from scanner import angel, api
from scanner.providers import demo

SPECS = "NFO:TESTCE:123:2099-01-01,MCX:TESTFUT:123:2099-01-02"
NOW = int(datetime.fromisoformat("2026-05-04T09:20:00+05:30").timestamp())


@pytest.fixture
def provider(monkeypatch):
    for key in (
        "API_KEY",
        "CLIENT_CODE",
        "JWT",
        "FEED_TOKEN",
        "PUBLIC_IP",
        "LOCAL_IP",
        "MAC_ADDRESS",
    ):
        monkeypatch.setenv("ANGEL_" + key, "test-only")
    return angel.SmartAPI(angel.watchlist(SPECS))


@pytest.mark.parametrize(
    "bad", ["", "NSE:SPOT:1:2027-01-01", SPECS + "," + SPECS, "NFO:BAD:abc:2027-01-01"]
)
def test_invalid_spec(bad):
    with pytest.raises(ValueError):
        angel.watchlist(bad)


@pytest.mark.parametrize("index", [0, 1])
def test_candles(provider, index):
    contract = provider.contracts[index]

    def respond(req):
        assert req.method == "POST" and str(req.url) == angel.CANDLES
        assert req.headers["Authorization"] == "Bearer test-only"
        payload = json.loads(req.content)
        assert payload["exchange"] == contract.exchange
        assert payload["todate"] == "2026-05-04 09:19"
        rows = [
            [f"2026-05-04T09:{i}:00+05:30", 101, 105, 99, 102, 100]
            for i in range(15, 21)
        ]
        return httpx.Response(200, json={"status": True, "data": rows[::-1]})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            return await provider.history(client, contract, NOW)

    bars = asyncio.run(run())
    assert len(bars) == 5 and bars[-1].end == NOW
    assert angel.history_frames(bars, 5)[0].volume == 500
    assert angel.history_frames(bars[:2] + bars[3:], 5) == []


def test_denied(provider):
    async def run():
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda r: httpx.Response(401))
        ) as client:
            await provider.history(client, provider.contracts[0], NOW)

    with pytest.raises(angel.SessionExpired):
        asyncio.run(run())


def test_subscription(provider, monkeypatch):
    state = SimpleNamespace(quotes={})
    now = int(time.time())

    class Socket:
        def __init__(self, url, additional_headers, **kw):
            assert (
                url == angel.SOCKET
                and additional_headers["x-feed-token"] == "test-only"
            )
            self.packets = iter(
                [
                    (2, 600, now),
                    (5, 1001, now),
                    (2, 900, now - 1),
                    (5, 1200, now - 40),
                    (1, 999, now),
                ]
            )

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def send(self, message):
            data = json.loads(message)
            assert data["action"] == 1 and data["params"]["mode"] == 1
            assert [g["exchangeType"] for g in data["params"]["tokenList"]] == [2, 5]

        async def recv(self):
            sample = next(self.packets, None)
            if not sample:
                raise EOFError
            code, price, stamp = sample
            return angel.PACKET.pack(1, code, b"123", 1, stamp * 1000, price)

    monkeypatch.setattr(angel, "DirectSocket", Socket)
    with pytest.raises(EOFError):
        asyncio.run(provider.subscribe(state))
    assert state.quotes["TESTCE"]["price"] == 6
    assert state.quotes["TESTFUT"]["price"] == 10.01


def test_angel_api(monkeypatch, tmp_path):
    monkeypatch.setattr(api, "FEED", "angel")
    monkeypatch.setenv("ANGEL_CONTRACTS", SPECS + ",MCX:EXPIRED:555:2000-01-01")
    monkeypatch.delenv("ANGEL_API_KEY", raising=False)
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str(tmp_path / "test.db"))
    with TestClient(api.app) as client:
        assert client.get("/history/TESTCE").status_code == 503
        state = api.app.state
        now = int(time.time())
        state.history["TESTCE"] = demo(0, now)
        state.quotes["TESTCE"] = {"price": 1, "timestamp": now * 1000}
        assert client.get("/history/TESTCE?minutes=15").json()["source"] == "angel"
        data = api.snapshot(api.app, now)
        assert data["rows"][0]["quote"]["price"] == 1
        assert data["rows"][2]["status"] == "Expired"
        assert "quote" not in api.snapshot(api.app, now + 31)["rows"][0]
        assert all(r["score"] is None and not r.get("trade") for r in data["rows"])
        assert set(client.get("/health").json()) == {"feed", "fresh", "connection"}
