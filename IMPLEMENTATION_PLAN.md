# Milestones

1. Foundation implemented for local development. Use typed providers, deterministic candles, SQLite and a modular FastAPI application.
2. Finish scanner validation. Verify approved read-only feeds, add history backfill, exchange sessions, contract metadata, spreads and multi-timeframe confirmation. Add configurable scoring and market regime tests.
3. Paper ledger with positions, partial fills, fees, automatic exit simulation and portfolio circuit breakers.
4. Options, derivatives, price structure and alerts with explicit field availability.
5. Reproducible event replay with realistic costs and walk-forward evaluation.
6. Train and calibrate ML only after leakage and baseline checks.
7. Harden persistence, monitoring, security and deployment.

## Phase 2A status

Public REST adapters, ranked spot and perpetual discovery, completed-candle strategies, persisted monitoring and the scanner dashboard are implemented on feature/live-crypto-scanner. Verify public network access and close the remaining validation gap before continuing to other markets. Run scanner.probe, inspect real 50-market warm-up, compare candles and best levels to each venue, verify timestamp and funding units, then observe reconnect and stale-data behavior in a permitted deployment. No execution or model training is in this milestone.

### Phase 2A connectivity follow-up

Streaming adapters, lifecycle safeguards, independent endpoint checks and local startup are implemented. The release gate remains open. Apply the approved host policy to a permitted runtime, verify the three named assets, evaluate all styles on completed bars, check reconnection and expand toward 50 markets following LIVE_VALIDATION.md. No qualified signal is a valid outcome.
