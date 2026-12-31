from itertools import pairwise

from .providers import Bar
from .strategies import indicators


def contiguous(bars):
    return all(b.end % 60 == 0 for b in bars) and all(
        b.end - a.end == 60 for a, b in pairwise(bars)
    )


def resample(bars, minutes):
    """Only complete UTC windows. Timestamps are exclusive close boundaries."""
    if not contiguous(bars):
        raise ValueError("Discontinuous minute history")
    if minutes == 1:
        return bars
    result = []
    for i in range(minutes, len(bars) + 1):
        last = bars[i - 1]
        if last.end % (60 * minutes):
            continue
        window = bars[i - minutes : i]
        result.append(
            Bar(
                end=last.end,
                open=window[0].open,
                close=last.close,
                high=max(b.high for b in window),
                low=min(b.low for b in window),
                volume=sum(b.volume for b in window),
            )
        )
    return result


def analysis(bars):
    frames = {}
    for minutes in (1, 5, 15):
        series = resample(bars, minutes)
        if len(series) >= 21:
            stats = indicators(series)
            delta = stats["fast"] - stats["slow"]
            frames[f"{minutes}m"] = dict(
                end=series[-1].end,
                trend="Up" if delta > 0 else "Down" if delta < 0 else "Flat",
                **stats,
            )
    return frames
