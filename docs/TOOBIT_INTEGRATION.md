# Toobit integration — Phase 3

This phase implements a **read-only** USDT-M adapter.

## Official API contract used
- REST base: https://api.toobit.com
- Server time: GET /api/v1/time
- Contract metadata: GET /api/v1/exchangeInfo
- Futures balances: GET /api/v1/futures/balance (USER_DATA)
- Positions: GET /api/v1/futures/positions (USER_DATA)
- Open orders: GET /api/v1/futures/openOrders (USER_DATA)
- WebSocket: wss://stream.toobit.com/quote/ws/v1
- Signed USER_DATA requests use X-BB-APIKEY and lowercase HMAC-SHA256 over the ordered query string, including timestamp and recvWindow.

## Asset allowlist
Only USDT-settled, linear contracts whose live metadata reports underlying in BTC, ETH, SOL, XAU, TRX and status TRADING are returned. This is a metadata filter, not a guarantee that every asset family is currently listed. No guessed symbol aliases are accepted.

## Quantity validation
For contract quantity q, underlying quantity is q × contractMultiplier. The adapter checks LOT_SIZE.minQty, LOT_SIZE.stepSize, and minTradePrecision using Decimal arithmetic. Contract metadata is authoritative; hard-coded minimum sizes are prohibited.

## Safety boundary
The adapter exposes no order placement, cancellation, leverage mutation, margin mutation, TP/SL mutation, close, or reverse methods. WebSocket data is informational only until freshness, sequence/gap, reconnect and clock-health controls are added and tested. A failed or stale feed must not be used for trading.

## Runtime
Install optional WebSocket support with `pip install -e ".[ws,dev]"`. REST read-only functionality uses the Python standard library. Never put API credentials in source, state.json, or logs. Use a read-only API key for this phase.
