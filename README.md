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

Angel One is an interface only. No credentials required or consumed.

See ARCHITECTURE.md for assumptions and PROGRESS.md for limits.
