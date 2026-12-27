# Binance USDⓈ-M Historical Research Dataset

## Scope and separation

This is a separate cross-venue research dataset. It is not Toobit market data and must never be merged into the Toobit archive or labeled as Toobit candles.

- Venue: Binance
- Market: USDⓈ-M Futures
- Interval: 15m
- Requested period: six calendar months, ending at the last fully closed candle according to the UTC collection clock
- Assets: BTC, ETH, SOL, TRX, XAU
- Official archive host: `data.binance.vision`
- Archive layout: `data/futures/um/daily/klines/{SYMBOL}/15m/{SYMBOL}-15m-YYYY-MM-DD.zip`

## Access path

A direct public REST attempt against `fapi.binance.com` from the GitHub-hosted runner returned HTTP 451. This is an access restriction from that environment, not evidence that the symbols or historical candles are absent. The workflow therefore uses Binance's official public-data archive host instead.

The official Binance Public Data repository documents daily and monthly archive files and identifies USD-M Futures kline files as data from the USD-M futures kline API. The collector uses daily files so it does not depend on monthly archive availability.

## Instrument identification

The archive paths use the explicit symbol mapping:
- BTC → BTCUSDT
- ETH → ETHUSDT
- SOL → SOLUSDT
- TRX → TRXUSDT
- XAU → XAUUSDT

The collection workflow does not claim a live `exchangeInfo` verification because the direct REST host was unavailable from its runner. A successful dated archive file plus its published checksum confirms that the specific symbol/date archive exists, but does not independently prove current tradability or current contract metadata. XAUUSDT is documented by Binance as a TradFi perpetual contract; the historical archive remains identified as Binance USD-M Futures data.

## Collection and quality

Each daily ZIP is downloaded from the official archive host, its published `.CHECKSUM` SHA-256 is verified, and its single CSV is parsed as 12-field OHLCV rows. The collector rejects malformed rows, duplicate/non-chronological timestamps, invalid OHLCV and bad ZIP/checksum data. Missing archive days and internal candle gaps are reported, never filled. The manifest includes venue, market, exact symbol, requested range, retrieval time, expected/missing count, coverage, gaps, each daily archive checksum, and SHA-256 of the normalized JSONL dataset.

Archives are written separately under `artifacts/binance_vision_historical`. The GitHub Actions artifact is named `binance-vision-usdm-15m-6mo` and retained for 30 days.

## Research restrictions

Binance candles may be used for separately labeled cross-venue model research after quality acceptance. They must not be used to claim Toobit execution prices, traded volume, fills, fees, funding, or strategy profitability on Toobit. Do not combine venue data into a single candle series without an explicit, reviewed cross-venue normalization design.
