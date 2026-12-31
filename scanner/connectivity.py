"""Independent, read-only HTTPS and WSS probes. Never print headers or bodies."""

import asyncio
import sys

import httpx
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidProxyStatus, InvalidStatus, WebSocketException

REST = [
    "https://api.binance.com/api/v3/exchangeInfo",
    "https://fapi.binance.com/fapi/v1/exchangeInfo",
    "https://api.bybit.com/v5/market/instruments-info?category=spot",
    "https://api.bybit.com/v5/market/instruments-info?category=linear&limit=1000&cursor=",
    "https://api.kraken.com/0/public/AssetPairs",
    "https://api.coindcx.com/exchange/ticker",
    "https://public.coindcx.com/market_data/candles?pair=B-BTC_USDT&interval=1m",
]
WS = [
    "wss://stream.binance.com:9443/ws",
    "wss://fstream.binance.com/public/ws",
    "wss://fstream.binance.com/market/ws",
    "wss://stream.bybit.com/v5/public/spot",
    "wss://stream.bybit.com/v5/public/linear",
    "wss://ws.kraken.com/v2",
    "wss://stream.coindcx.com/socket.io/?EIO=4&transport=websocket",
]


async def check(url):
    try:
        if url.startswith("https"):
            async with httpx.AsyncClient(timeout=12) as client:
                response = await client.get(url)
                print(url, response.status_code, "HTTP response")
                return response.is_success
        async with connect(url, open_timeout=12, close_timeout=3) as ws:
            await asyncio.wait_for(await ws.ping(), 5)
            print(url, 101, "upgrade and pong")
            return True
    except httpx.ProxyError as exc:
        print(url, "proxy CONNECT", 403 if "403" in str(exc) else "failed")
    except InvalidProxyStatus as exc:
        print(url, "proxy CONNECT", exc.response.status_code)
    except InvalidStatus as exc:
        print(url, "upgrade rejected", exc.response.status_code)
    except (OSError, httpx.HTTPError, WebSocketException) as exc:
        print(url, type(exc).__name__)
    return False


async def main():
    return int(not all([await check(url) for url in REST + WS]))


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
