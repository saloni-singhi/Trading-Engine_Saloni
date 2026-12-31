import itertools
from datetime import datetime, timedelta
from functools import lru_cache

import numpy as np

from .angel import IST
from .providers import UNIVERSE, Bar
from .strategies import indicators

LABELS = {5: "5m", 15: "15m", 30: "30m", 60: "1h", 240: "4h", 1440: "1d", 10080: "1w"}
MODES = {"Intraday": (5, 15, 30, 60), "Swing": (60, 240, 1440, 10080)}


def boundary(now, minutes):
    anchor = 4 * 86400 if minutes == 10080 else 0
    return (now - anchor) // (minutes * 60) * (minutes * 60) + anchor


@lru_cache(maxsize=112)
def synthetic(index, minutes, end):
    # Evaluate the same tick formula as demo() in vectorized minute blocks.
    _, _, base, drift, *_ = UNIVERSE[index]
    n = 48
    t = (
        np.arange(end // 60 - minutes * n + 1, end // 60 + 1).reshape(n, minutes)
        + index * 7
    )
    prices = base * (
        1
        + 0.012 * np.sin(t / 17)
        + 0.003 * np.cos(t / 3)
        + drift * 0.045 * np.sin(t / 43)
    )
    volume = (1300 + 200 * np.sin(t)).sum(axis=1)
    return [
        Bar(
            end=end - (n - i - 1) * minutes * 60,
            open=row[0] * (1 - drift * 0.0005),
            high=row.max() * 1.0007,
            low=row.min() * 0.9993,
            close=row[-1],
            volume=volume[i],
        )
        for i, row in enumerate(prices)
    ]


def combine(window):
    return Bar(
        end=window[-1].end,
        open=window[0].open,
        close=window[-1].close,
        high=max(b.high for b in window),
        low=min(b.low for b in window),
        volume=sum(b.volume for b in window),
    )


def indian_frames(halves, days, exchange, now):
    result = {30: halves, 1440: days, 60: [], 240: [], 10080: []}
    for minutes in (60, 240):
        size = minutes // 30
        for i, b in enumerate(halves):
            local = datetime.fromtimestamp(b.end, IST)
            offset = (
                local.hour * 60 + local.minute - (555 if exchange == "NFO" else 540)
            )
            if offset >= minutes and offset % minutes == 0 and i + 1 >= size:
                window = halves[i + 1 - size : i + 1]
                if all(y.end - x.end == 1800 for x, y in itertools.pairwise(window)):
                    result[minutes].append(combine(window))
    weeks = {}
    for day in days:
        stamp = datetime.fromtimestamp(day.end, IST).date()
        monday = stamp - timedelta(days=stamp.weekday())
        if monday + timedelta(days=7) <= datetime.fromtimestamp(now, IST).date():
            weeks.setdefault(monday, []).append(day)
    for week in weeks.values():
        if len(week) == 5:
            result[10080].append(combine(week))
    return result


def summarize(series):
    result = {}
    for minutes, bars in series.items():
        if len(bars) >= 21:
            stats = indicators(bars)
            delta = stats["fast"] - stats["slow"]
            result[LABELS[minutes]] = dict(
                end=bars[-1].end,
                trend="Up" if delta > 0 else "Down" if delta < 0 else "Flat",
                **stats,
            )
    return result


def modes(frames):
    result = {}
    for mode, intervals in MODES.items():
        trends = [frames.get(LABELS[m], {}).get("trend") for m in intervals]
        result[mode] = (
            "Incomplete"
            if None in trends
            else trends[0]
            if len(set(trends)) == 1
            else "Mixed"
        )
    return result
