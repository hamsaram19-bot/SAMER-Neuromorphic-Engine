# Prospective Shadow Holdout Protocol

## Why the current 30-day sample is not a holdout

The 30-day Toobit OHLCV window has already been inspected in prior benchmark and
parameter-sensitivity runs. Splitting that same window into earlier and later
segments now would not create an untouched holdout: the later candles have
already influenced human review and research decisions. The current workflow
must therefore label those results exploratory, not confirmatory.

## Freeze-before-collect protocol

A future confirmatory evaluation must use candles that close only after all of
the following have been recorded in a reviewed commit:

1. The exact model/replay configuration and code commit SHA.
2. The asset universe and 15-minute interval.
3. The predeclared cost scenarios and evaluation metrics.
4. The holdout start timestamp in UTC, strictly later than the freeze commit.
5. A minimum collection period of seven complete days (672 contiguous 15-minute
   candles per asset), with no gap filling or fabricated observations.

Do not inspect holdout performance, change parameters, or select assets while
the holdout is accumulating. If the dataset is incomplete, report it as
incomplete and wait; do not silently shorten the period. After the period is
complete, evaluate once against the frozen configuration and preserve the
result with the configuration SHA and exact timestamp range.

If any parameter or evaluation rule changes after the holdout start, that
period is no longer untouched. Freeze a new configuration and collect a new
future period.

## Current implementation boundary

The current 30-day rolling table does not preserve a dedicated immutable
prospective lockbox. This PR adds score-threshold auditability but does not
claim to create or evaluate a future holdout. A future implementation should
persist the holdout boundary and immutable evaluation artifact separately from
the rolling collector window, with explicit retention and access controls.

All work described here is research-only: no orders, no database writes from
the evaluator, no model training, no parameter promotion, and no execution
gating.
