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

GET /history/BTCUSDT?minutes=5 returns the current in-memory history and a freshness flag. Supported intervals are 1, 5 and 15 minutes. Only complete UTC windows are included. The dashboard shows EMA trend and RSI for each available interval. The demo plan requires matching 5m and 15m trends in the proposed direction.


See ARCHITECTURE.md for assumptions and PROGRESS.md for limits.
## Angel One observation mode

Use a private backend with an existing SmartAPI session and authorized data access. Default DEMO needs no credentials. Set FEED=angel and export these variables in the backend process only. Keep credentials out of chat, Git, web clients and logs. Do not enable HTTP or WebSocket debug logging.

| Variable | Purpose |
| --- | --- |
| ANGEL_CONTRACTS | Comma-separated EXCHANGE:TRADINGSYMBOL:SYMBOLTOKEN:YYYY-MM-DD entries for 1–10 active contracts |
| ANGEL_API_KEY, ANGEL_JWT | API key and current session JWT for both interfaces |
| ANGEL_CLIENT_CODE, ANGEL_FEED_TOKEN | Client code and session feed token for live quotes |
| ANGEL_LOCAL_IP, ANGEL_PUBLIC_IP, ANGEL_MAC_ADDRESS | Actual authorized client network details for historical REST requests |

Use exact symbols, tokens and expiry dates from the current Angel One instrument master. Use NFO for NSE derivatives and MCX for commodity derivatives. Verify mappings manually before each rollover. The adapter trusts those mappings. Never provide a password, PIN or TOTP seed to this application. Refresh expired sessions externally and restart the backend. HTTPS proxy placeholders may be unusable for WebSocket headers. Use a trusted runtime supporting both protocols.

Start the backend and frontend as above. Inspect /scan and /history/{symbol}?minutes=5 using the configured trading symbol. Check the feed, exchange, expiry, last close date and quote timestamp against your authorized data source. The health freshness flag measures the scanner loop only. An active exchange subscription requires recent ticks. A waiting row or a historical chart alone cannot establish that live data works.

Reference implementations are Angel One's [SmartConnect](https://github.com/angel-one/smartapi-python/blob/main/SmartApi/smartConnect.py) and [SmartWebSocketV2](https://github.com/angel-one/smartapi-python/blob/main/SmartApi/smartWebSocketV2.py).
