# Candle engine test matrix

## Master continuation traceability (baseline `f47852a`)

Status is for the complete requirement, not merely existence of a unit-tested helper. Live outputs remain WAIT/BLOCK.

| Requirement | Status | Current code | Existing tests | Missing integration / evidence |
|---|---|---|---|---|
| A Anchored Android tracker | PARTIAL | `ScreenCaptureService.kt`, `ScreenPriceEstimate.kt`, `candle_intelligence.ScreenCandleTracker` | `test_screen_candle_tracker.py`, Kotlin capture policies | No verified chart/scale identity or anchored Android continuity/closure; device required. |
| B Demo/Real isolation | PARTIAL | `detection_history.ResearchOutcomeHistory`, personal replay, `local_bridge.py`, `history.js` | `test_research_outcome_history.py`, HTTPS and UI tests | Outcome HTTP and database reads default to UNKNOWN and reject unscoped all-account reads; conflicting labelled CSV rejects before calculation; live Android and legacy observation/WAIT records UNKNOWN; selection is not authentication. |
| C 28 trusted gates | PARTIAL | `critical_gates.py`, `gate_evaluation.py`, `evidence_provenance.py`, [per-gate audit](gate-evidence-audit.md) | `test_gate_evaluation.py`, `test_evidence_provenance.py` | Rules exist; trustworthy evidence issuers/policies and live publisher absent. |
| D K3 | PARTIAL | `local_bridge.py` rescan, `DiagnosticRescan.kt` | `test_screen_bridge.py`, Kotlin rescan tests | Ticket is diagnostic only; no independently fresh, source-authenticated atomic candidate acquisition. |
| E Early predictions | PARTIAL | `early_research.py`, personal CSV replay | `test_early_research.py`, HTTPS and frontend tests | Offline hypothetical only; no persistent/live lifecycle, validated probability or forward outcomes. |
| F Signal checker | PARTIAL | `decision_lifecycle.py`, `detection_history.py` | `test_decision_lifecycle.py`, history tests | WAIT and hypothetical aggregates only; no confirmed signal or verified outcome producer. |
| G Patterns/zones | PARTIAL | `candle_intelligence.py` | `test_candle_intelligence.py`, `test_dual_market_research.py` | Causal shapes and prior-pivot zones only; requested durable pattern/zone lifecycle and multi-timeframe absent. |
| H News/volatility/risk | PARTIAL | `risk_controls.py`, `indicators.py`, dashboard | `test_risk_controls.py`, `test-risk-preview.js` | Manual data and preview only; no verified complete calendar, real loss history or session enforcement. |
| I Statistics/validation | PARTIAL | `dual_market_research.py`, `early_research.py`, `detection_history.py` | `test_dual_market_research.py`, `test_early_research.py` | Hypothetical walk-forward only; no verified account performance/calibration/forward sample. |
| J Backup/restore | PARTIAL | `history_backup.py` CLI, existing SQLite histories | `test_history_backup.py`: CLI, WAL, integrity, account partition, collision, interrupted publication and refusal of incompatible versions | Binary snapshots only into new private filenames; no in-place merge, account-specific export, encryption or multi-database atomicity. |
| K Android integration | PARTIAL | capture/OCR/bridge/bubble Android classes, local Python bridge | Kotlin unit CI, HTTPS tests | No anchored candle-to-signal path or on-device end-to-end proof. |
| L Security | PARTIAL | loopback TLS, token, private SQLite, bounds and explicit consent | `test_local_bridge.py`, Kotlin policy tests | No independent audit, device network audit, dependency vulnerability review or release assurance. |
| Market/source compatibility | EXTERNAL_BLOCKED | research-only provider and screen claims | source parser/schema tests | No independently authorized compatible feed, verified account/chart identity or physical device. |

Legacy direct OTC research exists; personal replay/CLI reject OTC and NORMAL imports cannot consume explicitly OTC-labelled rows. Unlabelled or falsely labelled inputs cannot be authenticated. No real trading or verified source is implied.

### External evidence needed (not substitutes for the software gaps above)

- An explicitly authorized, free or local, independently identifiable price source, with terms permitting use, trustworthy timestamps and a demonstrated instrument/timeframe mapping to the actual Quotex chart. Until then source quality, candle/price confirmation and genuine K3 cannot be verified.
- A consented supported Android device or emulator with the target workflow and privacy-safe test cases, to verify consent/revocation, foreground/background, rotation, frame timing, OCR, TLS and lifecycle behavior. An emulator alone cannot prove physical-device or broker compatibility.
- A legitimate independently verified account-context and instrument identity mechanism, without credential/session scraping. User selection and screen text are not broker authentication.
- Sufficient genuine, independently sourced, chronological forward observations with recorded definitions, costs and out-of-sample evaluation to support any accuracy, calibration or performance claim; synthetic and hypothetical results are insufficient.
- A qualified independent reviewer and documented scope/results for the security review. Local automated checks are not an independent audit.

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
