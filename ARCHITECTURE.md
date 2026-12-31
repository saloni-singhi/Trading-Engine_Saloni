# Data flow and assumptions

FastAPI lifespan owns the scanner and optional crypto stream. The demo provider aggregates four generated ticks per UTC minute into 100 bars per instrument. Provider records use Unix end seconds and finite positive OHLCV with range checks. Binance spot klines pass through the same schema only after close. Each stream keeps up to 100 bars in memory. Gaps invalidate scoring. The browser receives 48 candles via /stream. SQLite stores the first summary per source, symbol and close. No retention policy yet.

## One-minute scalping model

At least 60 contiguous bars are required. Future closes and ages of 75 seconds or more fail. Demo assumes continuous sessions, no expiry and an empty portfolio. All contract sizes and the 83 INR conversion per USDT are synthetic. No eligibility assumptions transfer to live markets.

The first matching rule wins. Breakout requires a close beyond the prior 20-bar range with at least 1.1 times average volume. Pullback requires a touch and recovery of EMA9 in the EMA9/21 trend. Momentum requires that trend, a directional close and RSI at least 60 or at most 40. RSI and ATR use simple 14-period windows. These are directional trend hypotheses without a separate regime classifier.

Entry uses the last close. The stop and suggested trail distance are twice ATR. Targets use one, two and three times this distance. The final target determines net reward divided by estimated loss, assuming the entire size exits there. Costs approximate a two basis point spread plus six basis points round trip for fees and slippage. No venue tax or gap model. Reject spreads above ten basis points, volume below 500, extreme or zero range, insufficient net reward or unaffordable lots. Size rounds down to a synthetic lot under both the risk budget and unleveraged capital cap. Defaults are ₹500,000 equity, 0.5% risk and minimum net reward of twice risk. Each candidate is independent.

DEMO alone normalizes the five implemented weights over 60 points. Trend and directional RSI contribute 15 each. Candle direction, above-average volume and net reward contribute 10 each. SMC, multi-timeframe, derivatives and ML are unavailable. Rounded scores at 90, 80, 70 and 60 map to exceptional, strong, qualified and watchlist. Lower values mean no trade. Plans appear only at 70 or above. This experimental scale cannot be compared to a fully populated score.
