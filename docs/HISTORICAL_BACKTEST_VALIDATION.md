# Historical Backtest & Validation Engine

## Purpose and safety boundary

The engine converts the existing causal candle shadow signal into a position-level historical simulation. It is research-only, has no exchange order adapter, and cannot enable live trading. A passing research threshold is not authorization to trade.

## Causality and execution

- The signal is computed only after candle t has closed.
- The earliest entry is candle t+1 open. No same-close fills.
- One open position per symbol; a new signal is considered only when flat.
- Position size is risk-budget based and capped by configured maximum leverage.
- Stop-loss and take-profit are attached to every simulated position.
- If stop and target both appear inside one OHLC candle, stop-loss is assumed first.
- If a candle opens beyond a stop or target, the open is used as the raw exit reference before adverse execution costs.
- Remaining positions are closed at the last available close.

## Cost and funding model

All costs are explicit inputs: fee bps per side, spread bps per side, and slippage bps per side. The CI run uses illustrative assumptions of 2 bps fee + 1 bps spread + 1 bps slippage per side (8 bps round-trip total). These are not verified Toobit fees or measured fills. Change them only with source-backed account tier / instrument data.

Funding is supported through timestamped events containing symbol, funding rate and mark price. Events must align to 15-minute candle boundaries. Positive funding is charged to longs and credited to shorts. When no funding archive is supplied, funding is not modeled; a zero funding total must not be interpreted as evidence that funding costs are zero.

## Sizing and portfolio constraints

Risk budget is a percentage of current cash equity. Quantity is limited by both stop-distance risk sizing and maximum notional leverage. The report records entries capped by leverage. This version supports one instrument at a time; it does not simulate cross-symbol shared margin, portfolio correlation, maintenance-margin tiers, liquidation, partial fills, exchange minimum quantities, tick sizes or queue position.

## Walk-forward validation

The historical window is split chronologically into contiguous test folds after a configurable warmup. Signal parameters are fixed and are not fitted on test data. Fold results are out-of-sample observations of the fixed heuristic, not evidence of machine-learning generalization.

The validation assessment requires at least 30 closed trades, positive net PnL after modeled costs, profit factor at least 1.1, maximum drawdown no greater than 20%, and at least 60% positive test folds. A failed criterion is reported with a reason code. Even RESEARCH_PASS_NOT_LIVE cannot authorize production or live order routing.

## Data provenance

The first automated run consumes the accepted six-month Binance Vision USD-M 15m archive. It is not Toobit data. Toobit public trades currently comprise only a short seed sample, and the historical Toobit candle endpoint previously returned a partial history. Toobit-specific conclusions require a complete, hash-verified Toobit OHLCV archive and corresponding funding history.

## Reproduction

    python -m pip install -e ".[dev]"
    python -m pytest -q
    python scripts/run_historical_backtest.py --data-dir artifacts/binance_vision_historical --output artifacts/historical_backtest --fee-bps-per-side 2 --spread-bps-per-side 1 --slippage-bps-per-side 1

The runner writes historical-backtest-validation.json with trades, costs, funding, equity curve, fold summaries, validation status and limitations.
