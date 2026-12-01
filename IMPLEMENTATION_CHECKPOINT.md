# Advanced Candle Intelligence — resumable checkpoint

Started 2026-12-01 on `arena/aeab445c-stg` at `5723be7521857339b392f386352da5d4d26d7eba`; worktree was clean, remote branch matched. Baseline: 49 Python tests and both controlled Node suites passed. Existing project: Kotlin accessibility companion and WAIT-only native bubble, local Python HTTPS bridge, static dashboard, opt-in SQLite detection history, research-only spot adapter, offline EMA backtests. No verified Quotex source or device; no CALL/PUT or trades. See `docs/checkpoint.md` for prior recovery/build history. Existing legacy indicator modules remain for compatibility, but the new candle-only mode never imports them.

## Implemented this attempt

- [x] `backend/candle_intelligence.py`: bounded historical CSV validation, explicit rows/cycles, gap and incomplete reporting, OTC rejection, Decimal candle microstructure, selected unconfirmed patterns, sequence summaries, delayed-confirmation swings, descriptive structure/regime and wick vs close breakout observations, limited critical gate statuses. All user imports return BLOCK for unverified market/source; no live directions.
- [x] `backend/candle_replay.py`: offline CLI replay with explicit timeframe and cutoff.
- [x] Authenticated same-origin local dashboard CSV replay endpoint and frontend, in-memory only and isolated from live bridge. Native bubble now identifies observed OTC as BLOCKED/WAIT. Android version 0.3.0 code 3.
- [x] Controlled engine, source isolation, no-lookahead, size, malformed data, OTC, local HTTPS and UI tests. Real third-party historical FX sample processed as unverified, not as Quotex: 500 rows, 500 analyzed, 0 missed/incomplete/invalid, BLOCK; no outcome or win rate. See `docs/candle-replay.md`.
- [x] Created implementation plan, test matrix and completion ledger. Updated Android/bridge and test workflow.
- [ ] Final full tests and CI build/verify, update this checkpoint with actual results and artifact location before finishing.

## Not completed

Comprehensive requested patterns, confirmation/quality scoring, source authorization, live feed, calibrated verification gates, dynamic clustered zones, BOS/CHoCH/sweeps/retests, multi-timeframe, similarity memory, signal lifecycle/outcomes, persistent candle cycles, candle-only backtest/walk-forward/forward validation, full Android native research UI, settings, analytics and device testing remain unimplemented. Do not treat the historical replay or previous EMA backtest as a live candle-only signal system. Full details: `docs/candle-engine-completion-ledger.md`.

## Exact next steps

Run all backend and three Node suites, inspect changes and secrets, trigger Android CI on current branch if permitted, wait for run and verify metadata. Update checkpoint/ledger with actual outcome, preserve all user work and explicitly report any failure. No available verified broker source or physical device; never label an import LIVE or enable operational directions.
