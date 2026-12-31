# Data flow and assumptions

FastAPI lifespan owns the scanner and optional crypto stream. The demo provider aggregates four generated ticks per UTC minute into 500 bars per instrument. Provider records use Unix end seconds and finite positive OHLCV with range checks. Binance spot klines pass through the same schema only after close. Each stream keeps up to 500 bars in memory. Gaps invalidate scoring. The browser receives 48 candles via /stream. SQLite stores the first summary per source, symbol and close. No retention policy yet.

## One-minute scalping model

At least 60 contiguous bars are required. Future closes and ages of 75 seconds or more fail. Demo generates continuous candles but screens by market session, no expiry and an empty portfolio. All contract sizes and the 83 INR conversion per USDT are synthetic. No eligibility assumptions transfer to live markets.

The first matching rule wins. Breakout requires a close beyond the prior 20-bar range with at least 1.1 times average volume. Pullback requires a touch and recovery of EMA9 in the EMA9/21 trend. Momentum requires that trend, a directional close and RSI at least 60 or at most 40. RSI and ATR use simple 14-period windows. These are directional trend hypotheses without a separate regime classifier.

Entry uses the last close. The stop and suggested trail distance are twice ATR. Targets use one, two and three times this distance. The final target determines net reward divided by estimated loss, assuming the entire size exits there. Costs approximate a two basis point spread plus six basis points round trip for fees and slippage. No venue tax or gap model. Reject spreads above ten basis points, volume below 500, extreme or zero range, insufficient net reward or unaffordable lots. Size rounds down to a synthetic lot under both the risk budget and unleveraged capital cap. Defaults are ₹500,000 equity, 0.5% risk and minimum net reward of twice risk. Each candidate is independent.

DEMO alone normalizes the six implemented weights over 70 points. Trend and directional RSI contribute 15 each. Candle direction, above-average volume, net reward and higher timeframe alignment contribute 10 each. SMC, derivatives and ML are unavailable. Rounded scores at 90, 80, 70 and 60 map to exceptional, strong, qualified and watchlist. Lower values mean no trade. Plans appear only at 70 or above. This experimental scale cannot be compared to a fully populated score.

Each higher timeframe needs at least 21 completed bars. EMA9 above EMA21 marks an uptrend and below marks a downtrend. A flat or opposing confirmation blocks the plan regardless of its score. Historical REST data replaces overlapping minutes and retains newer stream closes only when continuous.

## Angel One

The separate angel feed uses the historical candle endpoint and WebSocket V2 LTP subscriptions only. Session acquisition stays outside the process. REST queries the preceding seven days for the most recent 500 completed one-minute candles, pacing requests across contracts and refreshing near minute boundaries. Interpret naive starts as IST. Skip zero-volume minutes and split discontinuous runs before aggregation. The chart and indicators use the most recent run. History can return multiple runs. No filler candles. Automatic rollover is opt-in.

Live mode decodes the 51-byte little-endian LTP packet for segment 2 or 5, maps by segment and token, and assumes integer paise. Reject unrequested, expired, out-of-order or stale observations. Quotes age out after 30 seconds at snapshot time. Never infer candle volume from LTP or use these prices for orders. Verify packet scaling and timestamps against live entitlements before relying on the display. Sessions do not auto-renew. No live-mode trade plans.

## Longer intervals

Demo bars use the same tick formula evaluated in minute blocks. Binance uses native intervals aligned to UTC with Monday weekly boundaries. Angel One additionally requests 30-minute and daily data, builds complete 1h and 4h windows anchored at the IST open, and groups completed five-session weeks. Short weeks and partial windows are excluded. No cross-contract stitching. Stale higher intervals are omitted from trend summaries. The session and volume filter precedes demo scoring. No live provider can produce an order or a trade plan.
