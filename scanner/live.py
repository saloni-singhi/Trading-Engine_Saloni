import asyncio
import json
import os
import time

import httpx
from sqlalchemy import text

from .markets import Exchange, Quote, RateLimited, Settings
from .opportunities import STYLES, TERMINAL, advance, evaluate, frames
from .streaming import stream

ERRORS = (
    httpx.HTTPError,
    ValueError,
    KeyError,
    TypeError,
    IndexError,
    AttributeError,
    OverflowError,
)


def settings():
    return Settings(
        **{
            name: os.environ["CRYPTO_" + name.upper()]
            for name in Settings.model_fields
            if "CRYPTO_" + name.upper() in os.environ
        }
    )


def history(db, limit=100):
    with db.connect() as conn:
        records = conn.execute(
            text(
                "SELECT payload FROM crypto_signals ORDER BY updated DESC,id LIMIT :n"
            ),
            {"n": limit},
        )
        return [json.loads(record.payload) for record in records]


def persist(conn, signal, events, price, new=False):
    values = {
        "id": signal["id"],
        "updated": signal["updated"],
        "closed": int(signal["status"] in TERMINAL),
        "payload": json.dumps(signal, allow_nan=False),
    }
    sql = (
        "INSERT OR IGNORE INTO crypto_signals VALUES (:id,:updated,:closed,:payload)"
        if new
        else "UPDATE crypto_signals SET updated=:updated,closed=:closed,payload=:payload WHERE id=:id"
    )
    if not conn.execute(text(sql), values).rowcount:
        return False
    for status in events:
        conn.execute(
            text(
                "INSERT OR IGNORE INTO crypto_events(signal_id,observed,status,price) VALUES (:id,:updated,:status,:price)"
            ),
            dict(values, status=status, price=price),
        )
    return True


def observed_price(signal, quote, events):
    if not quote or not events or events == ["Expired"]:
        return None
    if events[0] == "Entry triggered":
        return quote.ask if signal["side"] == 1 else quote.bid
    return quote.bid if signal["side"] == 1 else quote.ask


class Scanner:
    def __init__(self, db, cfg):
        self.db = db
        self.cfg = cfg
        self.venues = cfg.venues()
        self.open = {}
        with db.connect() as conn:
            for record in conn.execute(
                text("SELECT payload FROM crypto_signals WHERE closed=0")
            ):
                signal = json.loads(record.payload)
                self.open[signal["id"].rsplit("/", 1)[0]] = signal
        self.reset(None, "Connecting")
        self.retry = {}
        self.restored = True

    def reset(self, venue, status):
        self.streamed = {}
        self.trades = {}
        self.venue = venue
        self.status = status
        self.quotes = {}
        self.symbols = []
        self.cache = {}
        self.data = {}
        self.ranked = 0
        self.tick = 0
        self.last_history = 0

    def interrupt(self, key, reason, now):
        s = self.open.pop(key)
        status = "Uncertain" if "triggered" in s else "Invalidated"
        s.update(status=status, updated=now, uncertain=True, reason=reason)
        with self.db.begin() as conn:
            persist(conn, s, [status], None)

    def disconnect(self, reason, all_symbols=False):
        for key, s in list(self.open.items()):
            if (
                s["venue"] == self.venue
                and s["market"] == self.cfg.market
                and (all_symbols or s["symbol"] in self.streamed)
            ):
                self.interrupt(key, reason, int(time.time()))
        self.streamed.clear()
        self.trades.clear()

    def closed(self, symbol, bar):
        cache = self.cache.get(symbol, {})
        bars = cache.get(1, [])
        # REST supplies the seed and repairs gaps. Do not splice across missing bars.
        if bars and bar.end == bars[-1].end + 60:
            cache[1] = (bars + [bar])[-500:]
            self.data[symbol] = frames(cache)
            self.last_history = time.time()

    def best(self, symbol, now):
        q = self.streamed.get(symbol)
        if q and -2 <= now - q.stamp < 15:
            base = self.quotes.get(symbol)
            if base and base.stamp > q.stamp + 3:
                return base, "POLLING"
            return q, "STREAMING"
        q = self.quotes.get(symbol)
        if q and -2 <= now - q.stamp < 15:
            return q, "POLLING"
        return None, "STALE" if q or symbol in self.streamed else "OFFLINE"

    def observe(self, symbol, channel, stamp, values, now):
        base = self.quotes.get(symbol)
        if not base or now - base.stamp >= 30:
            return
        if channel == "trade":
            if 0 < values < float("inf") and stamp >= base.stamp:
                self.trades[symbol] = (stamp, values)
            return
        old = self.streamed.get(symbol)
        if stamp < base.stamp or (old and stamp < old.stamp):
            return
        bid, bsize, ask, asize = map(float, values)
        if not 0 < bid < ask or min(bsize, asize) <= 0:
            return
        trade_time, price = self.trades.get(symbol, (base.stamp, base.price))
        if trade_time < base.stamp:
            trade_time, price = base.stamp, base.price
        if now - trade_time >= 15:
            return
        q = Quote(
            **(
                base.model_dump()
                | {
                    "bid": bid,
                    "ask": ask,
                    "depth": min(bid * bsize, ask * asize),
                    "stamp": stamp,
                    "price": price,
                }
            )
        )
        self.streamed[symbol] = q
        self.tick = max(self.tick, stamp)
        data = self.data.get(symbol, {})
        for style, intervals in STYLES.items():
            key = f"{self.venue}/{self.cfg.market}/{symbol}/{style}"
            s = self.open.get(key)
            if not s:
                continue
            if stamp - s["lastQuote"] >= 15:
                self.interrupt(key, "Quote gap", int(now))
                continue
            if "triggered" not in s and not all(
                m in data and data[m][0][-1].end == int(now) // (m * 60) * m * 60
                for m in intervals
            ):
                continue
            aligned = all(
                m in data and s["side"] * (data[m][1]["fast"] - data[m][1]["slow"]) > 0
                for m in intervals
            )
            previous = s["trailing"]
            events = advance(s, q, int(now), self.cfg, aligned, ordered_book=True)
            if events or previous != s["trailing"]:
                with self.db.begin() as conn:
                    persist(conn, s, events, observed_price(s, q, events))
            if s["status"] in TERMINAL:
                del self.open[key]

    def update(self, quotes, now):
        self.quotes = {
            q.symbol: q
            for q in quotes
            if q.symbol not in self.quotes or q.stamp >= self.quotes[q.symbol].stamp
        }
        if not self.symbols or now - self.ranked >= 900:
            self.symbols = [
                q.symbol
                for q in quotes
                if self.cfg.wants(self.venue, q.symbol) and q.eligible(now, self.cfg)
            ][: self.cfg.top]
            self.ranked = now
            if not self.symbols:
                raise ValueError("No liquid books")
        self.tick = max(
            (self.quotes[s].stamp for s in self.symbols if s in self.quotes), default=0
        )
        if not self.tick:
            raise ValueError("No quotes for selected universe")
        self.status = "Receiving quotes"

    def tracked(self):
        active = [
            s["symbol"]
            for s in self.open.values()
            if s["venue"] == self.venue and s["market"] == self.cfg.market
        ]
        return list(dict.fromkeys(self.symbols + active))

    async def load(self, provider):
        attempts = {}
        interest_due = {}
        while True:
            now = time.time()
            symbols = self.tracked()
            for symbol in set(self.cache) - set(symbols):
                self.cache.pop(symbol)
                self.data.pop(symbol, None)
            work = []
            for symbol in symbols:
                for m in (1, 30, 1440):
                    last = self.cache.get(symbol, {}).get(m, [])
                    end = int(now) // (m * 60) * m * 60
                    due = attempts.get((symbol, m), 0)
                    if (not last or last[-1].end != end) and now >= due:
                        work.append((due, m, symbol))
                if (
                    provider.perp
                    and provider.name == "binance"
                    and now >= interest_due.get(symbol, 0)
                ):
                    work.append((interest_due.get(symbol, 0), 9999, symbol))
            if not work:
                await asyncio.sleep(0.5)
                continue
            _, m, symbol = min(work)
            if m == 9999:
                interest_due[symbol] = now + 300
                try:
                    body, _ = await provider.get("openInterest", symbol=symbol)
                    amount = float(body["openInterest"])
                    if 0 <= amount < float("inf"):
                        provider.interest[symbol] = (amount, now)
                except (httpx.HTTPStatusError, httpx.ProxyError):
                    raise
                except ERRORS:
                    provider.interest.pop(symbol, None)
                continue
            attempts[symbol, m] = now + 12
            try:
                bars = await provider.history(symbol, m)
                if len(bars) < 22:
                    raise ValueError("Insufficient history")
                existing = self.cache.setdefault(symbol, {}).get(m, [])
                if existing and existing[-1].end > bars[-1].end:
                    continue
                self.cache[symbol][m] = bars
                self.data[symbol] = frames(self.cache[symbol])
                if m == 1:
                    self.last_history = time.time()
            except (httpx.HTTPStatusError, httpx.ProxyError) as exc:
                if isinstance(exc, httpx.ProxyError) or exc.response.status_code in (
                    401,
                    403,
                    451,
                ):
                    raise
                self.cache.get(symbol, {}).pop(m, None)
                self.data[symbol] = frames(self.cache.get(symbol, {}))
            except ERRORS:
                self.cache.get(symbol, {}).pop(m, None)
                self.data[symbol] = frames(self.cache.get(symbol, {}))

    async def prices(self, provider):
        start = time.time()
        while True:
            quotes = await provider.quotes()
            now = time.time()
            for q in quotes:
                if q.symbol in provider.interest:
                    amount, stamp = provider.interest[q.symbol]
                    if now - stamp < 360:
                        q.interest = amount
            self.update(quotes, now)
            if now - (self.last_history or start) > 180:
                raise ValueError("Candle feed stalled")
            await asyncio.sleep(5 if provider.name != "kraken" else 10)

    async def run(self):
        async with httpx.AsyncClient(timeout=8) as client:
            while True:
                for name in self.venues:
                    if self.retry.get(name, 0) > time.time():
                        continue
                    self.reset(name, "Connecting")
                    provider = Exchange(name, self.cfg, client)
                    jobs = [
                        asyncio.create_task(fn(provider))
                        for fn in (self.prices, self.load)
                    ]
                    if self.cfg.streaming:
                        jobs.append(asyncio.create_task(stream(self, provider)))
                    try:
                        done, _ = await asyncio.wait(
                            jobs, return_when=asyncio.FIRST_EXCEPTION
                        )
                        for job in done:
                            job.result()
                    except RateLimited as exc:
                        self.retry[name] = time.time() + exc.delay
                        self.disconnect("Rate limited", True)
                        self.reset(name, "Rate limited")
                    except ERRORS as exc:
                        status = (
                            exc.response.status_code
                            if isinstance(exc, httpx.HTTPStatusError)
                            else None
                        )
                        self.retry[name] = time.time() + (
                            900 if status in (403, 451) else 30
                        )
                        self.disconnect("Provider interruption", True)
                        self.reset(
                            name,
                            "Unavailable • "
                            + (str(status) if status else type(exc).__name__),
                        )
                    finally:
                        for job in jobs:
                            job.cancel()
                        await asyncio.gather(*jobs, return_exceptions=True)
                await asyncio.sleep(
                    max(
                        1,
                        min(self.retry.values(), default=time.time() + 1) - time.time(),
                    )
                )

    def snapshot(self, now):
        cfg = self.cfg
        rows = []
        current = {}
        prefix = f"{self.venue}/{cfg.market}/"
        for key, s in list(self.open.items()):
            if (
                self.restored
                or now - s["lastQuote"] >= 15
                or (s["market"] == "spot" and s["side"] < 0)
            ):
                self.interrupt(key, "Restart or missing market data", now)
        self.restored = False
        with self.db.begin() as conn:
            for key, s in list(self.open.items()):
                q = self.best(s["symbol"], now)[0] if key.startswith(prefix) else None
                data = self.data.get(s["symbol"], {})
                intervals = STYLES[s["style"]]
                ready = all(
                    m in data and data[m][0][-1].end == now // (m * 60) * m * 60
                    for m in intervals
                )
                if "triggered" not in s and not ready:
                    q = None
                aligned = ready and all(
                    s["side"] * (data[m][1]["fast"] - data[m][1]["slow"]) > 0
                    for m in intervals
                )
                # A watchlist observation is valid only for its original closed bar.
                # Re-evaluate the next close under a new unique ID.
                replaced = (
                    s["status"] == "Watchlist" and now >= s["time"] + intervals[0] * 60
                )
                if replaced:
                    s["expires"] = now
                before = s["lastQuote"]
                events = advance(s, q, now, cfg, aligned)
                if events or s["lastQuote"] != before:
                    persist(
                        conn,
                        s,
                        events,
                        observed_price(s, q, events),
                    )
                if key.startswith(prefix) and not replaced:
                    current[key] = s
                if s["status"] in TERMINAL:
                    del self.open[key]
            for symbol in self.tracked():
                q, transport = self.best(symbol, now)
                data = self.data.get(symbol, {})
                fresh = q is not None and -2 <= now - q.stamp < 15
                if fresh and symbol in self.trades:
                    ts, last = self.trades[symbol]
                    if ts > q.stamp and 0 <= now - ts < 15:
                        q = q.model_copy(update={"price": last})
                eligible = fresh and q.eligible(now, cfg)
                row = {
                    "symbol": symbol,
                    "market": "Crypto",
                    "ready": all(
                        m in data and data[m][0][-1].end == now // (m * 60) * m * 60
                        for m in (1, 3, 5, 15, 30, 60, 240, 1440)
                    ),
                    "transport": transport,
                    "quote": q.model_dump() | {"spread": q.spread} if fresh else None,
                    "status": "Stale quote"
                    if not fresh
                    else "Liquidity blocked"
                    if not eligible
                    else "Scanning"
                    if 1 in data and data[1][0][-1].end == now // 60 * 60
                    else "Waiting for candles",
                    "charts": {},
                    "signals": [],
                    "candles": [],
                }
                for style, intervals in STYLES.items():
                    bars = data.get(intervals[0], ([], None))[0]
                    row["charts"][style] = [b.model_dump() for b in bars[-48:]]
                    key = prefix + symbol + "/" + style
                    if key not in current and eligible and symbol in self.symbols:
                        candidate = evaluate(self.venue, q, style, data, now, cfg)
                        if candidate:
                            candidate["transport"] = transport
                        if candidate and persist(
                            conn, candidate, [candidate["status"]], q.price, new=True
                        ):
                            current[key] = self.open[key] = candidate
                    if key in current:
                        signal = current[key]
                        if fresh and (
                            "triggered" in signal
                            or (
                                eligible
                                and all(
                                    m in data
                                    and data[m][0][-1].end == now // (m * 60) * m * 60
                                    for m in intervals
                                )
                            )
                        ):
                            row["signals"].append(signal)
                rows.append(row)
        rows.sort(
            key=lambda r: max([s["score"] for s in r["signals"]], default=0),
            reverse=True,
        )
        modes = {r["transport"] for r in rows}
        transport = next(
            (v for v in ("STREAMING", "POLLING", "STALE") if v in modes), "OFFLINE"
        )
        return {
            "transport": transport,
            "feed": "live",
            "venue": self.venue,
            "market": cfg.market,
            "connection": self.status,
            "now": now,
            "lastUpdate": max(
                [r["quote"]["stamp"] for r in rows if r["quote"]],
                default=self.tick or None,
            ),
            "recent": history(self.db, 20),
            "rows": rows,
            "scanned": sum(r["status"] == "Scanning" for r in rows),
        }
