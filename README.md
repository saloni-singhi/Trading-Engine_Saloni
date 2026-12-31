# Meridian market scanner

Local, paper-only research prototype. DEMO starts without keys and uses entirely synthetic candles. There is no order route or simulated portfolio yet. Scores measure rule agreement. No strategy has been validated for profitability.

## Run locally

Use Python 3.12 and Node 24. Run from the project root.

```sh
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
npm --prefix frontend ci --cache /tmp/npm-cache
.venv/bin/python -m uvicorn scanner.api:app --host 127.0.0.1 --port 8000
```

From another terminal at the root run `npm --prefix frontend run dev -- --hostname 127.0.0.1`. Open the local dashboard on port 3000. Keep both services private. The browser uses the same hostname on port 8000. Set NEXT_PUBLIC_STREAM_URL at frontend build time for other WebSocket endpoints. The app has no authentication or TLS termination.

Check GET /health for fresh=true and GET /scan for seven DEMO rows. Select an instrument to inspect candles and rules. Updates arrive every three seconds. Prices change on minute boundaries.

```sh
.venv/bin/python -m pytest -q
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend start -- --hostname 127.0.0.1
```

Stop the development UI before running the production server. Optional container alternative is `docker compose up --build` with the same ports and a named database volume.

## Configuration

Export overrides from .env.example in your shell. No dotenv loader is required. The first startup applies migrations/001.sql. Use a single backend process. Set FEED=binance only to experiment with public closed candles. This uses HTTPS at api.binance.com for up to 500 closed minutes per symbol and WebSockets at stream.binance.com on port 9443 for new closes. Missing or stale history triggers another REST check every 30 seconds. Live data is observation-only and never falls back to synthetic prices. The feed status describes the WebSocket. Check each symbol for freshness separately.

GET /history/BTCUSDT?minutes=5 returns the current in-memory history and a freshness flag. Supported intervals in minutes are 1, 5, 15, 30, 60, 240, 1440 and 10080. Unavailable histories return HTTP 503. The dashboard shows EMA trend and RSI for each available interval. The demo plan requires matching 5m and 15m trends in the proposed direction.


See ARCHITECTURE.md for assumptions and PROGRESS.md for limits.
## Angel One observation mode

Use a private backend with an existing SmartAPI session and authorized data access. Default DEMO needs no credentials. Set FEED=angel and export these variables in the backend process only. Keep credentials out of chat, Git, web clients and logs. Do not enable HTTP or WebSocket debug logging.

| Variable | Purpose |
| --- | --- |
| ANGEL_CONTRACTS | Comma-separated EXCHANGE:TRADINGSYMBOL:SYMBOLTOKEN:YYYY-MM-DD entries for 1–10 active contracts |
| ANGEL_API_KEY, ANGEL_JWT | API key and current session JWT for both interfaces |
| ANGEL_CLIENT_CODE, ANGEL_FEED_TOKEN | Client code and session feed token for live quotes |
| ANGEL_LOCAL_IP, ANGEL_PUBLIC_IP, ANGEL_MAC_ADDRESS | Actual authorized client network details for historical REST requests |

Use exact symbols, tokens and expiry dates from the current Angel One instrument master. Use NFO for NSE derivatives and MCX for commodity derivatives. For manual watchlists, update mappings before each rollover. The adapter trusts those mappings. Never provide a password, PIN or TOTP seed to this application. Refresh expired sessions externally and restart the backend. HTTPS proxy placeholders may be unusable for WebSocket headers. Use a trusted runtime supporting both protocols.

Start the backend and frontend as above. Inspect /scan and /history/{symbol}?minutes=5 using the configured trading symbol. Check the feed, exchange, expiry, last close date and quote timestamp against your authorized data source. The health freshness flag measures the scanner loop only. An active exchange subscription requires recent ticks. A waiting row or a historical chart alone cannot establish that live data works.

Reference implementations are Angel One's [SmartConnect](https://github.com/angel-one/smartapi-python/blob/main/SmartApi/smartConnect.py) and [SmartWebSocketV2](https://github.com/angel-one/smartapi-python/blob/main/SmartApi/smartWebSocketV2.py).

## Automatic discovery and rollover

- Binance defaults to the original three spot symbols. Set BINANCE_TOP from 1 to 50 to rank active USDT spot markets hourly by 24-hour quote volume. BINANCE_MIN_USDT sets the turnover floor. Discovery requires both exchangeInfo and ticker/24hr access.
- For Angel One, choose ANGEL_CONTRACTS for fixed mappings or ANGEL_ROOTS for discovery. Never set both. Example roots are `NFO:NIFTY:FUT,MCX:GOLD:FUT`. Fixed-strike options use `NFO:NIFTY:CE:2400000` or PE with the exact numeric strike from the master, normalized without trailing decimals. The example is an identifier, not a recommended strike. There is no automatic ATM selection.
- The backend loads the [SmartAPI instrument master](https://smartapi.angelone.in/docs/ResponseStructure) at startup, hourly and on IST date changes. Set ANGEL_MASTER_FILE to an operator-maintained JSON copy outside the checkout for offline discovery. Keep it current. The file does not supply market prices.
- ROLL_DAYS is a calendar-day exclusion window from 0 to 30. Zero selects the nearest contract strictly after today. One also excludes tomorrow. The scanner replaces subscriptions and clears cached histories on a mapping change. Ambiguous or unavailable selections suspend the automatic watchlist and retry after a minute. Manual mappings do not roll. No holdings or orders are moved.

## Analysis and filters

The dashboard switches between scalping, intraday (5m, 15m, 30m, 1h) and swing (1h, 4h, daily, weekly). The latter two display EMA trend agreement and RSI only. They do not create entries. The chart and liquidity screen use one-minute data. Missing intervals show as incomplete. Young derivatives may never accumulate 21 weekly candles within a single contract.

The optional passed-only control shows rows passing the session and volume screen. These research defaults use IST weekdays, 09:15–15:30 for NFO and 09:00–23:30 for MCX. Crypto is continuous. Configure MCX_CLOSE for the contract group and season. Supply comma-separated ISO dates in MARKET_HOLIDAYS or exchange-specific NFO_HOLIDAYS and MCX_HOLIDAYS. There is no automatic holiday, special-session, or product-specific calendar. Check the [NSE schedule](https://betanseapi.nseindia.com/static/market-data/market-timings) and [MCX notices](https://www.mcxindia.com/market-operations) before use.

Volume must reach both MIN_VOLUME_CRYPTO, MIN_VOLUME_NFO or MIN_VOLUME_MCX for the relevant market and MIN_RELATIVE_VOLUME times the previous 20-minute median. Volumes use native feed units. The screen does not measure actual bid/ask depth or guarantee execution. Demo plans retain their separate 500-unit floor and simulated spread checks. All external feeds remain observation-only.
