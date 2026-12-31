"""Deterministic research rules. No account access, fills or order routing."""

from itertools import pairwise

from .providers import Bar
from .strategies import indicators, pullback

STYLES = {"Scalping": (1, 3, 5), "Intraday": (5, 15, 30), "Swing": (60, 240, 1440)}
HOLD = {"Scalping": 900, "Intraday": 21600, "Swing": 604800}
TERMINAL = {
    "Uncertain",
    "Target 3 reached",
    "Stop-loss triggered",
    "Invalidated",
    "Expired",
}


def group(bars, source, target):
    size = target // source
    if size == 1:
        return bars
    result = []
    for i in range(size, len(bars) + 1):
        if bars[i - 1].end % (target * 60):
            continue
        chunk = bars[i - size : i]
        if any(b.end - a.end != source * 60 for a, b in pairwise(chunk)):
            continue
        result.append(
            Bar(
                end=chunk[-1].end,
                open=chunk[0].open,
                close=chunk[-1].close,
                high=max(b.high for b in chunk),
                low=min(b.low for b in chunk),
                volume=sum(b.volume for b in chunk),
            )
        )
    return result


def frames(history):
    result = {}
    for m in (1, 3, 5, 15, 30, 60, 240, 1440):
        base = 1 if m < 30 else 30 if m < 1440 else 1440
        bars = group(history.get(base, []), base, m)[-100:]
        if len(bars) >= 22 and all(b.end - a.end == 60 * m for a, b in pairwise(bars)):
            result[m] = (bars, indicators(bars))
    return result


def vwap(bars):
    window = bars[-20:]
    return sum((b.high + b.low + b.close) * b.volume for b in window) / (
        3 * sum(b.volume for b in window)
    )


def vwap_retest(bars):
    line = vwap(bars)
    prev, last = bars[-2:]
    if prev.close > line and last.low <= line < last.close:
        return 1
    if prev.close < line and last.high >= line > last.close:
        return -1
    return 0


def retest(bars):
    prev, last = bars[-2:]
    upper = max(b.high for b in bars[-22:-2])
    lower = min(b.low for b in bars[-22:-2])
    if prev.close > upper and last.low <= upper < last.close:
        return 1
    if prev.close < lower and last.high >= lower > last.close:
        return -1
    return 0


def volume_breakout(bars, stats, cfg):
    if stats["volume"] < cfg.breakout_volume:
        return 0
    if bars[-1].close > max(b.high for b in bars[-21:-1]):
        return 1
    if bars[-1].close < min(b.low for b in bars[-21:-1]):
        return -1
    return 0


def rsi_momentum(bars, stats, cfg):
    for side in (1, -1):
        if (
            side * (stats["rsi"] - 50) >= cfg.momentum - 50
            and side * (bars[-1].close - bars[-2].close) > 0
        ):
            return side
    return 0


def evaluate(venue, quote, style, data, now, cfg):
    minutes = STYLES[style]
    if not quote.eligible(now, cfg) or quote.stamp < int(now) // 60 * 60:
        return None
    for m in minutes:
        if m not in data or data[m][0][-1].end != int(now) // (m * 60) * (m * 60):
            return None
    bars, stats = data[minutes[0]]
    last = bars[-1]
    side = 1 if stats["fast"] > stats["slow"] else -1
    if cfg.market == "spot" and side < 0:
        return None
    if any(side * (data[m][1]["fast"] - data[m][1]["slow"]) <= 0 for m in minutes):
        return None
    matches = {
        "EMA pullback": pullback(bars, stats),
        "VWAP retest": vwap_retest(bars),
        "Volume breakout": volume_breakout(bars, stats, cfg),
        "Breakout retest": retest(bars),
        "RSI momentum": rsi_momentum(bars, stats, cfg),
    }
    strategy = next(
        (s for s in cfg.strategies.split(",") if matches.get(s.strip()) == side), None
    )
    if not strategy:
        return None
    entry = last.close
    distance = cfg.atr_multiple * stats["atr"]
    if (
        not 0 < distance < entry / 4
        or max(abs(quote.bid - entry), abs(quote.ask - entry), abs(quote.price - entry))
        > distance * 0.5
    ):
        return None
    # Charge a full spread and configurable round-trip fees and slippage.
    cost = entry * (cfg.fees + cfg.slippage + quote.spread)
    rr = (3 * distance - cost) / (distance + cost)
    if rr < cfg.min_rr:
        return None
    points = {
        "Trend alignment": 30,
        "Strategy": 20,
        "Net reward": 10,
        "Relative volume": 15 if stats["volume"] >= 1 else 0,
        "RSI": 15 if side * (stats["rsi"] - 50) >= 5 else 0,
        "Candle direction": 10 if side * (last.close - last.open) > 0 else 0,
    }
    score = sum(points.values())
    direction = "LONG" if side == 1 else "SHORT"
    stop = entry - side * distance
    key = f"{venue}/{cfg.market}/{quote.symbol}/{style}/{last.end}"
    return {
        "id": key,
        "venue": venue,
        "market": cfg.market,
        "symbol": quote.symbol,
        "style": style,
        "direction": direction,
        "side": side,
        "strategy": strategy.strip(),
        "score": score,
        "points": points,
        "time": last.end,
        "created": now,
        "updated": now,
        "lastQuote": quote.stamp,
        "entry": entry,
        "zone": [entry - distance * 0.1, entry + distance * 0.1],
        "condition": "Next fresh ask in zone at or below entry"
        if side == 1
        else "Next fresh bid in zone at or above entry",
        "stop": stop,
        "trailing": stop,
        "distance": distance,
        "targets": [entry + side * distance * i for i in (1, 2, 3)],
        "rr": rr,
        "cost": cost,
        "holding": HOLD[style],
        "expires": last.end + 3 * minutes[0] * 60,
        "rationale": f"EMA9 {'above' if side == 1 else 'below'} EMA21 on {', '.join(str(m) + 'm' for m in minutes)}. RSI {stats['rsi']:.1f}, volume {stats['volume']:.2f}× average, ATR {stats['atr']:.8g}.",
        "invalidation": "Before entry: stop or first target crossed, liquidity lost or trend reversed. After entry: trailing stop or time limit.",
        "status": "Awaiting entry" if score >= cfg.min_score else "Watchlist",
        "reached": 0,
    }


def advance(signal, quote, now, cfg, aligned=True, *, ordered_book=False):
    """Return ordered transitions for one new observation. Never infer unseen fills."""
    if signal["status"] in TERMINAL:
        return []
    events = []

    def change(status):
        signal.update(status=status, updated=now)
        events.append(status)

    if now >= signal["expires"]:
        change("Expired")
        return events
    if (
        not quote
        or quote.symbol != signal["symbol"]
        or not -2 <= now - quote.stamp < 15
        or quote.stamp < signal["lastQuote"]
        or (quote.stamp == signal["lastQuote"] and not ordered_book)
    ):
        return []
    signal["lastQuote"] = quote.stamp
    side = signal["side"]
    price = quote.bid if side == 1 else quote.ask
    if "triggered" not in signal:
        cost = signal["entry"] * (cfg.fees + cfg.slippage + quote.spread)
        distance = signal["distance"]
        if (
            not aligned
            or (3 * distance - cost) < cfg.min_rr * (distance + cost)
            or not quote.eligible(now, cfg)
            or side * (price - signal["stop"]) <= 0
            or side * (price - signal["targets"][0]) >= 0
        ):
            change("Invalidated")
        elif signal["status"] == "Awaiting entry":
            touch = quote.ask if side == 1 else quote.bid
            if (
                signal["zone"][0] <= touch <= signal["zone"][1]
                and side * (touch - signal["entry"]) <= 0
            ):
                signal.update(
                    triggered=now,
                    expires=now + signal["holding"],
                    cost=cost,
                    rr=(3 * distance - cost) / (distance + cost),
                )
                change("Entry triggered")
        return events
    if side * (price - signal["trailing"]) <= 0:
        change("Stop-loss triggered")
        return events
    if signal["status"] == "Entry triggered":
        change("Active")
    for i, target in enumerate(signal["targets"], 1):
        if i > signal["reached"] and side * (price - target) >= 0:
            signal["reached"] = i
            change(f"Target {i} reached")
    if (
        signal["reached"]
        and side * (price - side * signal["distance"] - signal["trailing"]) > 0
    ):
        signal["trailing"] = price - side * signal["distance"]
    return events
