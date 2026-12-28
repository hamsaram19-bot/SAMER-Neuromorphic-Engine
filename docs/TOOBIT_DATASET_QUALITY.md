# Toobit dataset quality gate

This job validates the latest 30 days of 15-minute Toobit USDT-M OHLCV data for BTC, ETH, SOL, TRX, and XAU. It is read-only and never submits orders or writes to Supabase.

## Acceptance checks

For each asset, the validator requires exactly 2,880 rows, one verified linear USDT-M symbol, strictly increasing unique timestamps, 15-minute alignment, valid finite Decimal OHLCV values, valid OHLC bounds, no internal gaps, and exact alignment to the latest fully closed candle reported by Toobit server time.

The validator reads rows in bounded PostgREST pages (maximum 1,000 per request). It does not repair, interpolate, or delete data. Any failed asset makes the workflow fail and emits a reason code/message.

## Shadow dataset preparation

After validation, the exact same HistoricalCandle objects are passed to replay_candles_shadow. The output reports the number of replay records, valid regime assessments, and regime counts. Replay is chronological and uses current/prior OHLCV only; it creates no synthetic order-book data and has no execution capability.

This output is research preparation, not a training run, profitability claim, or live-trading approval. Existing negative Binance walk-forward/calibration findings remain unchanged; Toobit data is a separate venue dataset.

## Run

GitHub Actions runs the validator hourly at minute 7 and supports manual dispatch. Required secret: SUPABASE_SERVICE_ROLE_KEY. The public Supabase URL is configured in the workflow. No Toobit private credentials are required.
