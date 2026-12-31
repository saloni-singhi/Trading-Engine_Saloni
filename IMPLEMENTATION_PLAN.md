# Milestones

1. Foundation implemented for local development. Use typed providers, deterministic candles, SQLite and a modular FastAPI application.
2. Finish scanner validation. History backfill and multi-timeframe confirmation implemented. Angel One history and LTP adapter implemented with externally supplied sessions. Verify live read-only feeds and add exchange sessions, contract metadata and spreads. Add configurable scoring and market regime tests.
3. Paper ledger with positions, partial fills, fees, automatic exit simulation and portfolio circuit breakers.
4. Options, derivatives, price structure and alerts with explicit field availability.
5. Reproducible event replay with realistic costs and walk-forward evaluation.
6. Train and calibrate ML only after leakage and baseline checks.
7. Harden persistence, monitoring, security and deployment.
