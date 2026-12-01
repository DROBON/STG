# Advanced Candle Intelligence — resumable checkpoint

Started 2026-12-01 on `arena/aeab445c-stg` at `5723be7521857339b392f386352da5d4d26d7eba`; worktree was clean, remote branch matched. Baseline: 49 Python tests and both controlled Node suites passed. Existing project: Kotlin accessibility companion and WAIT-only native bubble, local Python HTTPS bridge, static dashboard, opt-in SQLite detection history, research-only spot adapter, offline EMA backtests. No verified Quotex source or device; no CALL/PUT or trades. See `docs/checkpoint.md` for prior recovery/build history. Existing legacy indicator modules remain for compatibility, but the new candle-only mode never imports them.

## Implemented this attempt

- [x] `backend/candle_intelligence.py`: bounded historical CSV validation, explicit rows/cycles, gap and incomplete reporting, OTC rejection, Decimal candle microstructure, selected unconfirmed patterns, sequence summaries, delayed-confirmation swings, descriptive structure/regime and wick vs close breakout observations, limited critical gate statuses. All user imports return BLOCK for unverified market/source; no live directions.
- [x] `backend/candle_replay.py`: offline CLI replay with explicit timeframe and cutoff.
- [x] Authenticated same-origin local dashboard CSV replay endpoint and frontend, in-memory only and isolated from live bridge. Native bubble now identifies observed OTC as BLOCKED/WAIT. Android version 0.3.0 code 3.
- [x] Controlled engine, source isolation, no-lookahead, size, malformed data, OTC, local HTTPS and UI tests. Real third-party historical FX sample processed as unverified, not as Quotex: 500 rows, 500 analyzed, 0 missed/incomplete/invalid, BLOCK; no outcome or win rate. See `docs/candle-replay.md`.
- [x] Created implementation plan, test matrix and completion ledger. Updated Android/bridge and test workflow.
- [x] Full local suite: 61 Python tests passed, 0 failed, 0 skipped; three controlled Node suites passed; Python compile, JS syntax, shell syntax and git diff checks passed. [Phone bridge CI](https://github.com/DROBON/STG/actions/runs/46732724413) passed for source `3ca1552b15670c7975f2eaf540bbe0ff270257b8`.
- [x] [Android CI](https://github.com/DROBON/STG/actions/runs/46733171262) succeeded for source `5687ef6e55bde758ca03a3918b1030bb3c238479`: 9 Android unit tests passed, 0 failed/skipped. APK built and inspected, debug signature verified, artifact uploaded, downloaded on runner after a retry and verified byte-for-byte/hash. `STG-Analyzer-debug.apk`, package `com.stg.marketsync`, version 0.3.0 (code 3), min SDK 26, target SDK 35, 852367 bytes, SHA-256 `619df506b1fa9f7c6f330cee101e428af24095ae5daf7416af28b121507ff405`. [Artifact 15533697528](https://github.com/DROBON/STG/actions/runs/46733171262/artifacts/15533697528), expires 2026-12-15. Artifact-store host is inaccessible from this sandbox; verification was runner-side, not local/device installation.
- [x] Previous run `46732724476` built and signed the APK but failed at artifact re-download (`Artifact not found`); the next run used uploaded artifact ID and retry. Its first download attempt also failed, retry succeeded, with no unresolved failure. No physical device/emulator test.

## Not completed

Comprehensive requested patterns, confirmation/quality scoring, source authorization, live feed, calibrated verification gates, dynamic clustered zones, BOS/CHoCH/sweeps/retests, multi-timeframe, similarity memory, signal lifecycle/outcomes, persistent candle cycles, candle-only backtest/walk-forward/forward validation, full Android native research UI, settings, analytics and device testing remain unimplemented. Do not treat the historical replay or previous EMA backtest as a live candle-only signal system. Full details: `docs/candle-engine-completion-ledger.md`.

## Exact next steps

Next: verify a genuinely authorized free source and actual market identity on a consented device; implement calendar-aware persistent cycle tracking, full candle-only strategy/confirmation and chronological outcome backtesting; then atomic generation-bound source validation and publication, complete native UX and device tests. Do not activate signals until every prerequisite is independently evidenced. No verified broker source or physical device is available; never label an import LIVE or enable operational directions.
