# Advanced Candle Intelligence — implementation boundary

Historical snapshot: OTC rejection and absence of screen capture stated below have since been superseded by optional unverified OTC research and consented capture. See [current completion ledger](candle-engine-completion-ledger.md) and [screen observation](screen-observation.md). No live signals are enabled.

## Existing architecture and safety

At start: Kotlin `com.stg.marketsync` companion with user-configured accessibility field and native WAIT-only overlay; Python stdlib loopback HTTPS bridge and static dashboard; optional SQLite detection history; offline indicator research; 49 Python tests and two Node controlled suites. Git source checkpoint: `5723be7521857339b392f386352da5d4d26d7eba`. No actual approved live Quotex price, verified market ID, OTC support, device validation, or active signal engine. Existing indicator-based historical tools remain intact and are separate from candle-only replay.

## Implemented scope

`backend/candle_intelligence.py` implements bounded, deterministic **unverified historical import** analysis solely from OHLC: exact Decimal price handling, validation, body/wicks/ratios, 2/3/5/10/20/30-candle sequence summaries, selected explicitly defined unconfirmed pattern shapes, a two-right-bar-confirmed strict swing pivot, simple prior-confirmed structure, directional/choppy heuristic, and wick-versus-close breakout observations. It never imports EMA/RSI/MACD or other indicators. The assumptions, shapes and thresholds are heuristic, not calibrated signals. No pattern on its own triggers a direction.

CSV rows are time-ordered, UTC period-aligned, bounded to 500 rows and 2,000 total cycles. Each row is analyzed or marked INVALID/INCOMPLETE; missing periods between supplied timestamps are marked MISSED if already closed or INCOMPLETE if not, without creating OHLC. Excessive gaps reject the import. Expected cycles before the first/after the last supplied row are not inferred; weekend/session closures are not known and may be marked MISSED. Invalid data resets the analysis window and leaves sequence integrity failed; a rejected CSV has no partial report. Swing pivots are reported only at their confirmation bar, and earlier results are unchanged when later bars change. Field `as_of` is a user-declared cutoff in CLI; the local dashboard uses server clock.

User claims of pair and NORMAL are **not proof**. The research engine returns BLOCK for all imports because identity, source, OTC exclusion and freshness are UNKNOWN; explicit OTC input is rejected. The live bridge/bubble remain WAIT-only and native OTC displays BLOCKED. There is no pathway from imported candles to live signals or trading. The authenticated dashboard endpoint `/api/dashboard/candle-replay` only accepts same-origin sessions and bounded CSV, keeps data in memory, and exposes cycles as unverified research. The app has no capture or upload of screen content. No imported candles are persisted.

## Still required, not claimed complete

A comprehensive pattern library, calibrated context/confirmation, dynamic clustered support/resistance zones, BOS/CHoCH and sweep/retest, robust regime suitability, multi-timeframe alignment, market/source verification, live feed and scanner, per-cycle persistence, quality scoring, pattern similarity, lifecycle/outcome tracking, candle-only signal backtest/walk-forward/forward tests, performance statistics, normal-market signal activation, and complete Android UX are not implemented. The present BLOCK gate is deliberately not an authorization for future signals. A signal pipeline must atomically revalidate generation and source freshness at publication and reading; user-input flags cannot authorize a feed. Physical-device accessibility and overlays, latency, market identity, security audit and real-time compatibility require separate evidence.

For scope and reproducible testing see [ledger](candle-engine-completion-ledger.md), [test matrix](candle-engine-test-matrix.md), and [checkpoint](../IMPLEMENTATION_CHECKPOINT.md).
