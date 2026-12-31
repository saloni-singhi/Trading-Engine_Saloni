# Local paper scanner and validation

Use the feature/live-crypto-scanner checkout. Python 3.12, Node.js 24 and npm are needed for native startup. No cloud account, API key, broker session or order permissions are required. Use only venues and instruments permitted on your network and in your jurisdiction. Examples below select Bybit spot. Substitute binance or kraken where appropriate. Only Bybit and Binance support perpetuals here.

## macOS

Install Python 3.12 from python.org and Node 24 from nodejs.org. From the project root in Terminal run

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
npm --prefix frontend ci
npm --prefix frontend run build
.venv/bin/python -m scanner.probe --provider bybit --market spot
.venv/bin/python run_scanner.py --provider bybit
```

## Linux

Install Python 3.12 with venv support and Node 24 with npm. On Ubuntu 24.04 the Python packages are python3.12 and python3.12-venv. From the project root run

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
npm --prefix frontend ci
npm --prefix frontend run build
.venv/bin/python -m scanner.probe --provider bybit --market spot
.venv/bin/python run_scanner.py --provider bybit
```

## Windows PowerShell

Install Python 3.12 with the Python launcher and Node 24 with npm. Open a new PowerShell window at the project root. The commands require no script execution policy changes.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
.\.venv\Scripts\python.exe -m scanner.probe --provider bybit --market spot
.\.venv\Scripts\python.exe run_scanner.py --provider bybit
```

## Docker Compose

Install Docker Engine and Compose v2 or Docker Desktop. Use a POSIX shell or the PowerShell equivalents below. Run from the project root.

```sh
export FEED=live CRYPTO_PROVIDERS=bybit CRYPTO_MARKET=spot CRYPTO_SYMBOLS=BTC,ETH,SOL CRYPTO_TOP=3 CRYPTO_STREAMING=true
docker compose up --build
```

```powershell
$env:FEED='live'
$env:CRYPTO_PROVIDERS='bybit'
$env:CRYPTO_MARKET='spot'
$env:CRYPTO_SYMBOLS='BTC,ETH,SOL'
$env:CRYPTO_TOP='3'
$env:CRYPTO_STREAMING='true'
docker compose up --build
```

In another terminal run `docker compose exec scanner python -m scanner.probe --provider bybit --market spot` or `docker compose exec scanner python -m scanner.verify bybit --streaming`. Stop with Ctrl+C and `docker compose down`. Keep the named volume for persistent history. For an approved managed-network CA see README.md.

## What to verify

Open [the local dashboard](http://127.0.0.1:3000) and [health endpoint](http://127.0.0.1:8000/health). Both services are local. Ctrl+C stops the native launcher. It pins one venue and defaults to BTC, ETH and SOL. Kraken uses XBTUSD for Bitcoin, ETHUSD and SOLUSD. Other adapters use USDT. Confirm exchange, instrument, quote currency, timestamps, 24-hour volume and bid/ask against the venue before interpreting any output. A chart alone does not prove freshness.

1. Run the single-provider probe above. For a full diagnostic only where all listed endpoints are permitted, run `.venv/bin/python -m scanner.connectivity` and `.venv/bin/python -m scanner.probe`. The former checks HTTPS and WebSocket upgrades with ping/pong. The latter checks prices, spread, volume, metadata-filtered identities and completed OHLCV including timestamps for the three base assets. For derivatives use `--market perpetual` and verify funding and open interest against the particular contract. CoinDCX is connectivity-only.
2. While the scanner is running, in another terminal run `.venv/bin/python -m scanner.verify bybit --streaming --count 3 --timeout 300`. On Windows replace `.venv/bin/python` with `.\.venv\Scripts\python.exe`. The verifier rejects demo snapshots and mismatched venues. It requires simultaneous fresh data, eight warmed intervals and at least one observed price change. It checks the direction, levels and modeled net R of any returned signals. A successful scan can have zero signals. A flat price sample can time out.
3. Confirm the per-row transport, compare the price and candles with the source and inspect all three styles. Confirm a clean reconnect after temporarily disconnecting and restoring your own network. Check /signals and /events for missing-coverage flags. Run with `--poll` and omit `--streaming` from the verifier to test REST only. Polling cannot establish every intervening crossing.
4. Stop and restart with `--top 10`, then 25 and 50. Change the verifier count accordingly. For Compose clear CRYPTO_SYMBOLS, change CRYPTO_TOP and run `docker compose up -d` after each change. Respect rate limits and allow longer warm-up on Kraken. A low eligible count does not justify relaxing safeguards.

## Settings and failure handling

The launcher sets FEED, CRYPTO_PROVIDERS, CRYPTO_MARKET, CRYPTO_TOP, CRYPTO_SYMBOLS and CRYPTO_STREAMING. For automatic failover use the direct backend command in README.md with an ordered list of permitted providers. CRYPTO_SYMBOLS is a comma-separated list of base assets, blank for ranking. Extra native risk and liquidity settings are in .env.example. Export them in the shell. No .env file is required.

- **OFFLINE** means the scanner has no usable feed. A CONNECT 403 is a proxy denial. Ask the network owner to review the exact destination. An exchange-origin 403 or 451 requires venue eligibility review. Never bypass controls. A certificate error requires an approved trust chain.
- **STALE** means previous data is too old. Check UTC clock synchronization, candle gaps, and /health. There is no simulated fallback.
- **POLLING** means snapshots are from public REST. Check WebSocket access. **STREAMING** means at least one instrument has a fresh streamed book. Check each instrument’s label. REST still supplies discovery, history and recovery. A handshake alone does not establish valid subscriptions.
- **DEMO** means synthetic data. Launch explicitly with `--provider demo`. It is excluded from live validation.
- If startup reports occupied ports, stop the previous local scanner or dashboard. If the UI cannot connect, check ports 8000 and 3000, and remove any obsolete NEXT_PUBLIC_STREAM_URL override before rebuilding. Use one backend worker per database.
