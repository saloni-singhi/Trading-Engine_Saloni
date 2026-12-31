from .risk import plan
from .strategies import STRATEGIES
from .timeframes import analysis, contiguous

WEIGHTS = {
    "trend": 15,
    "technical": 15,
    "action": 10,
    "volume": 10,
    "reward": 10,
    "alignment": 10,
}


def scan(instrument, bars, now, source="demo", spread=0.0002, eligible=True):
    symbol, market, _, _, lot, fx = instrument
    row = {
        "symbol": symbol,
        "market": market,
        "source": source,
        "time": bars[-1].end if bars else None,
        "candles": [b.model_dump() for b in bars[-48:]],
        "status": "Waiting",
        "score": None,
    }
    if len(bars) < 60:
        return row
    if not 0 <= now - bars[-1].end < 75 or not contiguous(bars):
        return dict(row, status="Stale or incomplete")
    frames = analysis(bars)
    stats = frames["1m"]
    row.update(frames=frames, **stats)
    if source != "demo" or not eligible or bars[-1].volume < 500:
        return dict(row, status="Eligibility unavailable")
    for strategy in STRATEGIES:
        side = strategy(bars, stats)
        if side:
            break
    else:
        return dict(row, status="No trade")
    if len(frames) < 3:
        return dict(row, status="Waiting for history")
    aligned = all(
        frames[key]["trend"] == ("Up" if side > 0 else "Down") for key in ("5m", "15m")
    )
    last = bars[-1]
    trade = plan(last.close, stats["atr"], side, lot, fx, spread)
    if not trade:
        return dict(row, status="Risk blocked")
    checks = {
        "trend": side * (stats["fast"] - stats["slow"]) > 0,
        "technical": side * (stats["rsi"] - 50) > 5,
        "action": side * (last.close - last.open) > 0,
        "volume": stats["volume"] >= 1,
        "reward": True,
        "alignment": aligned,
    }
    score = round(
        100 * sum(WEIGHTS[k] for k in checks if checks[k]) / sum(WEIGHTS.values())
    )
    status = next(
        label
        for floor, label in [
            (90, "Exceptional"),
            (80, "Strong"),
            (70, "Qualified"),
            (60, "Watchlist"),
            (0, "No trade"),
        ]
        if score >= floor
    )
    return dict(
        row,
        strategy=strategy.__name__,
        direction="Long" if side > 0 else "Short",
        checks=checks,
        score=score,
        status=status if aligned else "Trend conflict",
        trade=trade if aligned and score >= 70 else None,
    )
