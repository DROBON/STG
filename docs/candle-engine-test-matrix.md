# Candle engine test matrix

| Area | Implemented verification | Missing or limitations |
|---|---|---|
| Validation & cycles | Positive finite OHLC, order, duplicates, UTC alignment, missing gaps, invalid/incomplete, bounded input; zero-range does not divide by zero. | In-memory replay only; calendar-aware expected sessions, persistence and real source verification absent. |
| Microstructure | Body, wick, ratios, close location, Decimal precision and zero-range unit tests. | Full distribution model, wick abnormality/exhaustion calibration absent. |
| Patterns | Doji/pin/marubozu and selected engulfing/harami/inside/outside/tweezer/piercing/dark-cloud/star/three-candle shapes; selected positive and negative tests. All unconfirmed, never directions. | Many requested patterns, full boundary, trend/zone context, confirm/invalidate tests absent. |
| Structure | Strict pivot requires two closed right bars; no-look-ahead test; higher/lower structure and wick vs close breakout heuristic. | Dynamic zones, BOS, CHoCH, retest/sweep, robust contextual assessment absent. |
| Market and gates | Legacy OTC endpoint rejects; new separately routed OTC/NORMAL research stays unverified and BLOCK; 28-gate fail-closed inventory; mismatches invalid. | No verified production eligibility pipeline or complete gate lifecycle. |
| Integration/security | Authenticated same-origin localhost HTTPS replay; unauthorized, cross-origin, OTC, size tests; static UI handles import, offline, background and rejects malformed LIVE/CALL response. | No real browser/device end-to-end or security audit. |
| Historical replay | Earlier decisions unchanged when later candles change; observed genuine external normal-FX sample processed as UNVERIFIED_IMPORT. | No candle-only outcome backtest, walk-forward, forward validation or verified Quotex results. |
| Android | Existing controlled Kotlin bubble tests; OTC blocked indicator added; build evidence separately documented. | No physical device tests, no Kotlin candle engine/native research UI. |

Run `python3 -m unittest discover -s backend/tests -v` and `node frontend/test-dashboard.js && node frontend/test-history.js && node frontend/test-candle-replay.js`. For current results, see the checkpoint; the earlier 61-test figure was a historical snapshot. Synthetic inputs are solely tests. No test data is presented as live. See checkpoint for Android CI and APK evidence.
