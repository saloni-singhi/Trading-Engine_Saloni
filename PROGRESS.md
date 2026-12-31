# Session status

The empty checkout now has a working Phase 1 foundation and a partial Phase 2 demo scanner. Seven backend tests and one frontend test passed. The production build passed. Chromium confirmed seven rows, filters, chart selection and WebSocket refresh. Docker Compose configuration validated. Images were not built. Starlette warns about the test client's httpx dependency.

The cloud proxy rejected Binance REST and WebSocket probes with HTTP 403. The optional WebSocket domain was proposed in the environment draft. Angel One has a protocol only. No live signals, options, fills, backtests, portfolio limits, AI, alerts or performance evidence are available. Next milestone is read-only ingestion with verified market metadata and replay tests before paper positions.

## Phase 2A cryptocurrency research

Branched from main at fa0e564. Added public Bybit and Binance spot/perpetual feeds and Kraken spot, top-50 ranking, three styles, five deterministic rules, quote-side monitoring, SQLite event history and dashboard controls. CoinDCX was evaluated only. Default DEMO and the legacy observation feed are preserved.

Validation used 33 passing backend tests and 3 passing frontend tests, a production build and Chromium checks for offline behavior, a controlled WebSocket fixture, and the existing seven-row DEMO. Fixture checks include adapters, OHLCV, risk, signal state, duplicate suppression and failover. Real public checks for Binance spot and perpetuals, Bybit spot and perpetuals, Kraken and CoinDCX all failed at the cloud proxy with HTTP 403. Zero live instruments verified. No exchange response, trading performance or order execution is claimed.

Both Docker production images built successfully using the optional compose.build-ca.yaml mount for the trusted host CA bundle. The original cloud build failed certificate validation without that mount.

### Connectivity follow-up

Implemented streaming subscriptions for Binance, Bybit and Kraken, labeled REST fallback, filtering of stale and out-of-order events, spot-short rejection and interruption accounting. Added endpoint diagnostics, a local launcher and staged verifier. All 47 backend and 3 frontend tests passed, along with the production Next.js build and both Docker image builds. Chromium confirmed OFFLINE with zero prices in the blocked environment. Linux startup was exercised. Native macOS and Windows execution remains untested.

Seven HTTPS probes and seven WebSocket attempts were denied at proxy CONNECT. Zero live instruments verified. See CONNECTIVITY.md for per-endpoint results. This milestone is implemented but awaiting external live validation.
