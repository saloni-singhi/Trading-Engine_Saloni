import os
from datetime import date, datetime
from itertools import pairwise
from math import isfinite
from statistics import median

from .angel import IST

HOLIDAYS = {
    date.fromisoformat(day)
    for day in os.getenv("MARKET_HOLIDAYS", "").split(",")
    if day
}
CLOSURES = {
    market: {
        date.fromisoformat(day)
        for day in os.getenv(market + "_HOLIDAYS", "").split(",")
        if day
    }
    for market in ("NFO", "MCX")
}
MCX_END = datetime.strptime(os.getenv("MCX_CLOSE", "23:30"), "%H:%M").time()


def session(market, now):
    if market == "Crypto":
        return True
    local = datetime.fromtimestamp(now, IST)
    segment = "NFO" if market == "Index" else market
    if local.date() in CLOSURES.get(segment, set()):
        return False
    if local.weekday() >= 5 or local.date() in HOLIDAYS:
        return False
    minute = local.hour * 60 + local.minute
    if market in ("NFO", "Index"):
        return 555 <= minute < 930
    return market == "MCX" and 540 <= minute < MCX_END.hour * 60 + MCX_END.minute


def screening(market, bars, now):
    if not session(market, now):
        return "Session closed"
    if (
        len(bars) < 21
        or not 0 <= now - bars[-1].end < 75
        or any(b.end - a.end != 60 for a, b in pairwise(bars[-21:]))
        or not session(market, bars[-1].end - 1)
    ):
        return "Waiting for fresh history"
    key = "NFO" if market == "Index" else market.upper()
    try:
        minimum = float(
            os.getenv("MIN_VOLUME_" + key, "500" if market != "Crypto" else "0")
        )
        ratio = float(os.getenv("MIN_RELATIVE_VOLUME", "0.5"))
    except ValueError:
        return "Invalid liquidity limits"
    if not all(isfinite(v) and v >= 0 for v in (minimum, ratio)):
        return "Invalid liquidity limits"
    if bars[-1].volume < max(minimum, ratio * median(b.volume for b in bars[-21:-1])):
        return "Low liquidity"
    return "Passed"
