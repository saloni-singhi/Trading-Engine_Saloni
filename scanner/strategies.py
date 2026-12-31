import numpy as np


def ema(values, period):
    avg = values[0]
    for value in values[1:]:
        avg += (value - avg) * 2 / (period + 1)
    return float(avg)


def indicators(bars):
    closes = np.array([b.close for b in bars])
    ranges = [
        max(b.high, a.close) - min(b.low, a.close)
        for a, b in zip(bars[-15:], bars[-14:])
    ]
    moves = np.diff(closes[-15:])
    total = abs(moves).sum()
    return {
        "fast": ema(closes, 9),
        "slow": ema(closes, 21),
        "atr": float(np.mean(ranges)),
        "rsi": float(100 * moves.clip(min=0).sum() / total) if total else 50.0,
        "volume": bars[-1].volume / float(np.mean([b.volume for b in bars[-21:-1]])),
    }


def breakout(bars, stats):
    last = bars[-1].close
    if stats["volume"] >= 1.1:
        if last > max(b.high for b in bars[-21:-1]):
            return 1
        if last < min(b.low for b in bars[-21:-1]):
            return -1
    return 0


def pullback(bars, stats):
    last = bars[-1]
    fast = stats["fast"]
    if fast > stats["slow"] and last.low <= fast < last.close:
        return 1
    if fast < stats["slow"] and last.high >= fast > last.close:
        return -1
    return 0


def momentum(bars, stats):
    for side in (1, -1):
        if (
            side * (stats["fast"] - stats["slow"]) > 0
            and side * (stats["rsi"] - 50) >= 10
            and side * (bars[-1].close - bars[-2].close) > 0
        ):
            return side
    return 0


STRATEGIES = (breakout, pullback, momentum)
