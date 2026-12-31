# Phase 2A network validation record

**Implemented but awaiting external live validation.** Both scanner.probe and the independent scanner.connectivity test ran from the cloud checkout, including the approved outside-sandbox retry with the managed proxy retained. All 14 destination attempts failed before exchange communication. The running proxy policy contained none of these eleven hosts. The restricted environment draft includes them. The draft has no runtime effect until applied. No credentials were sent.

| Provider and route | Requested HTTPS endpoint | Requested WSS endpoint | HTTPS / WSS |
|---|---|---|---|
| Binance spot | `https://api.binance.com/api/v3/exchangeInfo` | `wss://stream.binance.com:9443/ws` | proxy 403 / proxy 403 |
| Binance USD-M | `https://fapi.binance.com/fapi/v1/exchangeInfo` | `wss://fstream.binance.com/public/ws` and `wss://fstream.binance.com/market/ws` | proxy 403 / both proxy 403 |
| Bybit spot | `https://api.bybit.com/v5/market/instruments-info?category=spot` | `wss://stream.bybit.com/v5/public/spot` | proxy 403 / proxy 403 |
| Bybit perpetual | `https://api.bybit.com/v5/market/instruments-info?category=linear&limit=1000&cursor=` | `wss://stream.bybit.com/v5/public/linear` | proxy 403 / proxy 403 |
| Kraken spot | `https://api.kraken.com/0/public/AssetPairs` | `wss://ws.kraken.com/v2` | proxy 403 / proxy 403 |
| CoinDCX evaluation | `https://api.coindcx.com/exchange/ticker` and `https://public.coindcx.com/market_data/candles?pair=B-BTC_USDT&interval=1m` | `wss://stream.coindcx.com/socket.io/?EIO=4&transport=websocket` | both proxy 403 / proxy 403 |

Every reported HTTP code came from the managed proxy at CONNECT. The proxy was reachable. Destination DNS resolution could not be established. No destination TLS handshake, HTTP exchange response, WebSocket upgrade or subscription was verified. No evidence establishes geographic rejection by an exchange. The correct remediation is to apply the approved domain grants to the running environment or use a separately authorized local network. Do not disable TLS or evade network policy.

The actual single-venue launcher, API, verifier and browser all reported zero fresh instruments. No external prices, volume, bid/ask, contract metadata, open interest, funding, candles or signals were observed. The 3 → 10 → 25 → 50 expansion, real price comparisons, and actual interruption recovery remain pending. See [local validation](LIVE_VALIDATION.md) for the procedure. Automated fixtures cover code paths only.

Protocol references used for implementation include [Binance spot](https://developers.binance.com/docs/binance-spot-api-docs/web-socket-streams), [Binance futures](https://developers.binance.com/docs/derivatives/usds-margined-futures/websocket-market-streams), [Bybit subscriptions](https://bybit-exchange.github.io/docs/v5/ws/connect), [Kraken ticker](https://docs.kraken.com/api/docs/websocket-v2/ticker/), [Kraken OHLC](https://docs.kraken.com/api/docs/websocket-v2/ohlc/) and [CoinDCX](https://docs.coindcx.com/). CoinDCX remains diagnostic-only.
