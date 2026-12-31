"""Resolve watchlist rules against the public SmartAPI instrument master."""

import asyncio
import json
import os
import time
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

import httpx

from .angel import IST, SmartAPI, watchlist

MASTER = (
    "https://margincalculator.angelone.in/OpenAPI_File/files/OpenAPIScripMaster.json"
)


def select(records, rules, today, lead):
    if not 0 <= lead <= 30 or not 1 <= len(rules) <= 10:
        raise ValueError("Invalid rollover or watchlist size")
    choices = {key: [] for key in rules}
    for r in records:
        segment = r.get("exch_seg")
        if segment not in ("MCX", "NFO"):
            continue
        kind = r.get("instrumenttype", "")
        prefix = f"{segment}:{r.get('name')}:"
        if not any(rule.startswith(prefix) for rule in choices):
            continue
        symbol = r.get("symbol", "")
        if kind in {"FUTIDX", "FUTSTK", "FUTCOM"}:
            key = prefix + "FUT"
        elif kind in {"OPTIDX", "OPTSTK", "OPTFUT", "OPTCOM"} and symbol.endswith(
            ("CE", "PE")
        ):
            key = (
                prefix
                + symbol[-2:]
                + ":"
                + format(Decimal(str(r["strike"])).normalize(), "f")
            )
        else:
            continue
        if key not in choices:
            continue
        expiry = datetime.strptime(r["expiry"], "%d%b%Y").date()
        if expiry > today + timedelta(days=lead):
            choices[key].append((expiry, symbol, r["token"]))
    specs = []
    for key in rules:
        matches = sorted(choices[key])
        if not matches or (len(matches) > 1 and matches[0][0] == matches[1][0]):
            raise ValueError("Missing or ambiguous contract")
        expiry, symbol, token = matches[0]
        specs.append(f"{key.split(':')[0]}:{symbol}:{token}:{expiry}")
    return watchlist(",".join(specs))


async def resolve(today):
    path = os.getenv("ANGEL_MASTER_FILE")
    if path:
        content = await asyncio.to_thread(Path(path).read_bytes)
    else:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.get(MASTER)
            response.raise_for_status()
            content = response.content
    return await asyncio.to_thread(
        lambda: select(
            json.loads(content),
            os.environ["ANGEL_ROOTS"].split(","),
            today,
            int(os.getenv("ROLL_DAYS", "0")),
        )
    )


async def supervise(state):
    jobs = []
    checked = 0
    last_day = None
    try:
        while True:
            today = datetime.now(IST).date()
            if today != last_day or time.monotonic() - checked >= 3600:
                try:
                    contracts = await resolve(today)
                except (
                    InvalidOperation,
                    ValueError,
                    TypeError,
                    KeyError,
                    AttributeError,
                    OSError,
                    httpx.HTTPError,
                ):
                    contracts = []
                if contracts != state.contracts or not contracts:
                    for task in jobs:
                        task.cancel()
                    await asyncio.gather(*jobs, return_exceptions=True)
                    state.history.clear()
                    state.quotes.clear()
                    state.extended.clear()
                    state.history_status.clear()
                    state.rest_status = None
                    state.contracts = contracts
                    state.connection = (
                        "Connecting"
                        if contracts
                        else "Discovery unavailable • retrying"
                    )
                    jobs = []
                    if contracts:
                        provider = SmartAPI(contracts)
                        jobs = [
                            asyncio.create_task(fn(state))
                            for fn in (provider.poll, provider.stream, provider.longer)
                        ]
                last_day = today if contracts else None
                checked = time.monotonic()
            await asyncio.sleep(60)
    finally:
        for task in jobs:
            task.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)


def rank_spot(symbols, tickers, count, minimum):
    import math
    import re

    valid = {
        item["symbol"]
        for item in symbols
        if item["status"] == "TRADING"
        and item.get("isSpotTradingAllowed") is True
        and item["quoteAsset"] == "USDT"
        and re.fullmatch(r"[A-Z0-9]+USDT", item["symbol"])
    }
    ranked = []
    for item in tickers:
        if item["symbol"] in valid:
            amount = float(item["quoteVolume"])
            if math.isfinite(amount) and amount >= minimum and amount > 0:
                ranked.append((-amount, item["symbol"]))
    if not ranked:
        raise ValueError("No eligible spot instruments")
    return [(s, "Crypto", None, None, None, None) for _, s in sorted(ranked)[:count]]


async def spot(count, minimum):
    async with httpx.AsyncClient(
        base_url="https://api.binance.com/api/v3/", timeout=15
    ) as client:
        info = await client.get("exchangeInfo")
        info.raise_for_status()
        tickers = await client.get("ticker/24hr")
        tickers.raise_for_status()
        return rank_spot(info.json()["symbols"], tickers.json(), count, minimum)
