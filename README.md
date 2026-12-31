# Meridian market scanner

**Phase 2A is implemented but awaiting external live validation.** See [local startup and verification](LIVE_VALIDATION.md) for macOS, Linux, Windows and Docker, plus [endpoint diagnostics](CONNECTIVITY.md). Public streaming defaults on for FEED=live. Set CRYPTO_STREAMING=false for explicit REST polling. Streaming still needs public REST access for discovery and indicator warm-up. No credentials are required.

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

Export overrides from .env.example in your shell. No dotenv loader is required. Startup applies migrations 001 and 002 idempotently. Use a single backend process. The legacy FEED=binance setting is separate from FEED=live. Set FEED=binance only to experiment with public closed candles. This requires WebSocket access to stream.binance.com on port 9443, waits for 60 consecutive closes for indicators and never generates eligible signals. No fallback or history backfill. Angel One is an interface only. No credentials required or consumed.

See ARCHITECTURE.md for assumptions and PROGRESS.md for limits.

## Phase 2A public cryptocurrency scanner

Use only exchanges available and permitted in your location. No exchange accounts, API keys, order endpoints or execution services are used. The live spot scanner rejects short plans. Perpetuals support both directions. DEMO remains the default. The live scanner never substitutes demo candles. Live validation is still pending because this development environment rejected the public endpoints at its network proxy.

After installing dependencies as above, pick one market per process. Run the following from the project root in separate terminals.

```sh
FEED=live CRYPTO_MARKET=spot CRYPTO_PROVIDERS=bybit,binance,kraken .venv/bin/python -m uvicorn scanner.api:app --host 127.0.0.1 --port 8000
```

```sh
npm --prefix frontend run build
npm --prefix frontend start -- --hostname 127.0.0.1
```

For linear perpetuals set CRYPTO_MARKET=perpetual and CRYPTO_PROVIDERS=bybit,binance. For a single venue set CRYPTO_PROVIDERS to just its lowercase name. Use one worker. Keep the same SQLite file across restarts. For DEMO omit FEED or set FEED=demo.

### Provider evaluation

| Public interface | Data used or evaluated | Cloud probe |
|---|---|---|
| [Bybit V5](https://bybit-exchange.github.io/docs/v5/market/tickers) | Spot and linear perpetual tickers, USDT turnover, best bid/ask size, funding and open interest where populated, [klines](https://bybit-exchange.github.io/docs/v5/market/kline) | Proxy 403 |
| [Binance spot](https://developers.binance.com/docs/binance-spot-api-docs/rest-api/market-data-endpoints) and [USD-M](https://developers.binance.com/docs/derivatives/usds-margined-futures/market-data/rest-api/Open-Interest) | USDT spot and perpetuals, book tickers, klines, premium index and open interest | Proxy 403 |
| [Kraken spot](https://docs.kraken.com/api/docs/rest-api/get-ticker-information/) | USD spot ticker and [OHLC](https://docs.kraken.com/api/docs/rest-api/get-ohlc-data/). Uses HTTP Date for response freshness because the ticker omits individual trade times. | Proxy 403 |
| [CoinDCX](https://docs.coindcx.com/) | Evaluated public ticker and candle routes. Pair identifiers and book lookup require a separate mapping. Probe only, excluded from failover. | Proxy 403 |

The opt-in command `.venv/bin/python -m scanner.probe` contacts all four exchanges. Run only where permitted. It returns nonzero if any route fails validation. For each implemented adapter it checks eligible books, three history intervals and a later price change. A flat sample does not prove a connection outage. The probe tests CoinDCX reachability only. The standard test suite uses local fixtures.

### How to read the dashboard

The banner shows the exchange and market. LIVE requires fresh ticker data. An empty or offline table is expected if no provider works. The scanning count requires fresh minute history and a usable quote. Higher intervals warm separately. The history panel shows recent observations from all sources, each labeled. Select a style to change the chart from one minute to five minutes or one hour. Hover candles to inspect OHLC. The overlays show research levels. A chart can remain visible while the latest quote is missing. Check the row status and update time.

| Style | Entry candle | Required EMA confirmation | Maximum monitoring window after entry |
|---|---|---|---|
| Scalping | 1m | 3m, 5m | 15 minutes |
| Intraday | 5m | 15m, 30m | 6 hours |
| Swing | 1h | 4h, 1d | 7 days |

The backend ranks up to CRYPTO_TOP (1–50) eligible books every 15 minutes by 24h quote turnover. Instrument metadata refreshes hourly. Common stablecoin bases are excluded. Existing observations can remain monitored outside the top list. Minimum turnover and the smaller best-level notional are in the exchange quote currency. Spread, fee and slippage settings are fractions. All defaults in .env.example are research assumptions. Adjust costs to the applicable venue. Net R assumes a complete exit at T3, one spread, round-trip fees and slippage. Funding is displayed separately and excluded from net R. No fill simulation, margin or account risk checks are implied.

EMA9/21 must agree across all three completed intervals. The first matching rule in CRYPTO_STRATEGIES wins. Pullbacks reclaim EMA9. VWAP retests use a rolling 20-bar typical-price VWAP. Breakouts require a close outside the prior 20 bars and a configurable multiple of their mean volume. Retests require the previous breakout and a successful test of its level. Momentum uses a directional close and a configurable RSI threshold mirrored for shorts. ATR and RSI use simple 14-period windows. Quality points measure agreement, with 30 for alignment, 20 for the strategy, 10 for net reward, 15 each for volume and RSI confirmation and 10 for candle direction. These are not win probabilities.

The entry zone extends 10% of the initial stop distance around the signal close. The initial stop distance is CRYPTO_ATR_MULTIPLE times ATR. After the first target, the trail follows observed exit quotes by that distance without widening. Watchlist observations expire on the next entry candle. Qualified setups require a later executable-side quote inside the favorable half of the zone within three entry intervals. A stop, T1 before entry, loss of liquidity, trend reversal or inadequate net reward invalidates the pending setup. Targets and stops are sampled observations, not trades. Gaps, outages and between-sample crossings can be missed.

### Monitoring and recovery

GET /health reports quote freshness and scanner state. GET /scan and WebSocket /stream supply the snapshot. GET /signals?limit=100 returns stored plans and GET /events?signal_id=... returns ordered transitions. URL-encode the signal ID. Signal history alone is insufficient for a historical tick replay.

Public REST polling is paced per venue. Batch quote polls wait five seconds between requests (ten on Kraken), plus network and pacing time. Browser snapshots arrive every three seconds. Books older than 15 seconds cannot create signals. Incomplete, missing or conflicting candles cannot confirm an entry. No tick-by-tick guarantee is provided. HTTP 429 and 418 responses pause the venue for at least the supplied retry interval. A failed feed rotates to the next configured compatible venue with new quote and candle caches. Historical signals retain their original venue. Coverage interruptions invalidate untriggered signals and mark affected active observations uncertain. Another exchange cannot trigger them. A healthy fallback stays selected until it fails or the service restarts.

### Container builds on a managed network

If the build proxy uses a private certificate authority already trusted by your host, set BUILD_CA_FILE to the full path of your approved PEM trust bundle. On Debian the default is /etc/ssl/certs/ca-certificates.crt. Run `docker compose -f compose.yaml -f compose.build-ca.yaml build`. This optional BuildKit mount is available only during pip and npm installation and preserves TLS checks. It does not install certificates in the resulting images or change runtime access. Use `FEED=live docker compose up --no-build` for the built scanner and UI on the standard local ports. Compose passes FEED, CRYPTO_PROVIDERS, CRYPTO_MARKET, CRYPTO_TOP, CRYPTO_SYMBOLS and CRYPTO_STREAMING to the backend. Other overrides require explicit container environment settings.
