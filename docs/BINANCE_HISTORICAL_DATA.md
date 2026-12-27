# Binance USDⓈ-M Historical Research Dataset

## Scope and separation

This is a separate cross-venue research dataset. It is not Toobit market data and must never be merged into the Toobit archive or labeled as Toobit candles.

- Venue: Binance
- Market: USDⓈ-M Futures
- Interval: 15m
- Requested period: six calendar months, ending at the last fully closed candle according to Binance server time
- Assets: BTC, ETH, SOL, TRX, XAU
- Public endpoint: `GET https://fapi.binance.com/fapi/v1/klines`
- Instrument metadata: `GET /fapi/v1/exchangeInfo`

## Instrument acceptance

The collector resolves instruments from live exchange metadata. It requires `status=TRADING`, `quoteAsset=USDT`, and `marginAsset=USDT). BTC, ETH, SOL, and TRX must be `PERPETUAL`; XAU must be `TRADIFI_PERPETUAL`. Missing or mismatched instruments are marked unavailable rather than guessed.

## Collection and quality

The public client has no account, signing, or order methods. The collector pages forward using `startTime`, `endTime`, and a maximum page size of 1500. It rejects malformed, duplicate, non-chronological, and non-progressing pages. Candle gaps are reported, never filled. The manifest includes venue, market, exact symbol, contract type, requested range, retrieved time, expected/missing count, coverage, gaps, and SHA-256.

Archives are written separately under `artifacts/binance_historical`. The GitHub Actions artifact is named `binance-usdm-15m-6mo` and retained for 30 days.

## Research restrictions

Binance candles may be used for separately labeled cross-venue model research after quality acceptance. They must not be used to claim Toobit execution prices, traded volume, fills, fees, funding, or strategy profitability on Toobit. Do not combine venue data into a single candle series without an explicit, reviewed cross-venue normalization design.
