# Candle engine test matrix

## Core-engine continuation — OPEN

`AxisPriceEstimateTest.kt` exercises synthetic OCR labels plus actual color-extractor geometry, same-frame bracketing and unverified result, and rejects stale, changed, missing, clipped or extrapolated inputs. `test_live_geometry_integration.py` and HTTPS `test_geometry_association_https_to_tracker_and_eligibility` exercise a synthetic Android-format axis claim through the actual bridge, check unverified provenance, BLOCK for live modules/history and WAIT/K3 BLOCKED, and verify no research-history writer is called. These are separate synthetic stages, not a real Android-to-bridge device test or proof of candle identity/closure. Existing tests cover scope, gaps, replay, malformed OHLC, OTC and diagnostic ticket races.

Local: 294 Python tests and four frontend suites passed; compile, syntax and diff checks passed. [Phone CI](https://github.com/DROBON/STG/actions/runs/46930428427) and [Android CI](https://github.com/DROBON/STG/actions/runs/46930428424) passed at `7d8dcc95b450b313251bb7804625cc221c20bbb0`, including 72 Kotlin tests, debug build, lint and artifact verification. The follow-up HTTPS test passed in [phone CI 46931306107](https://github.com/DROBON/STG/actions/runs/46931306107) at `56c67a1`. Verified source, verified closed candles, actual eligible live analysis and genuine K3 remain NOT IMPLEMENTED/BLOCKED.

## Remaining-blockers sprint traceability — OPEN

| Requirement | Implementation and verification | Remaining |
|---|---|---|
| Axis candidate extraction/consistency | Separate consented in-crop OCR, bounded line count, confidence/clip/number/ordering/precision and same-frame geometry checks; conservative sample comparison/reset in `AxisScaleEvidence.kt`; synthetic `AxisScaleEvidenceTest.kt` exercises ambiguous, changed, resized, missing, stale, gap and replay cases | Android CI passed synthetic tests; device behavior is not verified. No correctness guarantee for labels, scroll/zoom or all missed changes. Axis-based price mapping BLOCK; manual estimate remains a separate unverified one-frame option. |
| Identity / candle stage boundary | `screen_research_eligibility.py` returns visual claim, parsed candidate and separate BLOCK stages for validation, independent support, closure and research; `test_live_geometry_integration.py` rejects client-forged trust, account, closure, timestamp and scale. Dashboard checks stage labels and rejects forged PASS. | No authorized independent identity/time/closed-candle issuer or verified market history. Synthetic transport cannot prove real source. |
| K3 / gate safety | `test_gate_evaluation.py` checks stale, missing, changed scope/frame/candle/scale/recheck and mismatched candle envelope; existing HTTPS and race tests cover one-use diagnostic ticket and WAIT | This is not candidate-bound genuine K3; no trusted live policy/source or directional authorization exists. |
| Device/source verification | [Protocol](batch-a-verification-protocol.md) covers permission, scope changes, candle boundary/reference, scale, interruptions, recheck and forward observation. | NOT PERFORMED: physical device, broker/account/source identity, forward performance and independent security review. |

Local regression: 293 Python tests, all four frontend suites, Python compilation, JS/shell syntax and diff checks passed. No local JDK, Kotlin compiler, SDK or adb. [Phone CI](https://github.com/DROBON/STG/actions/runs/46926036552) passed at `c693c2163215c3050f67a1ae10d6ecdca30226e7`; subsequent source change was Android-only. [Android CI](https://github.com/DROBON/STG/actions/runs/46926724038) passed at `b634a2c359a9f3fe2ddfe2df0a12161828976ec6`, including debug assembly, 69 Kotlin tests, lint and runner-side artifact verification. None of these is device validation.

## Consolidated continuation — OPEN

| Requirement | Evidence | Remaining |
|---|---|---|
| Directional imported shapes | `test_directional_pattern_lifecycle.py`: causal prefix equality, 2-bar formation range/refs, up/down, adverse invalidation, opposing names, touch dedup/re-entry, expiry, gaps, account separation, generic-only history and BLOCK; `test-candle-replay.js`: text-only display and forged signal/scope rejection | Shared experimental heuristic, not validated pattern-specific confirmation; response-only, unverified CSV, no live path. |
| Broader Batch A | [Consolidated inventory](batch-a-consolidated-inventory.md), [gate audit](gate-evidence-audit.md), existing tests below | Axis candidates/drift, independently verified candle/source/closure, live research and genuine K3 remain unfinished. Device, broker, forward-performance and independent security verification absent. |

Local regression in this continuation: 291 Python tests, four frontend suites, Python compilation, JS and shell syntax and `git diff --check` passed. Android build/test/lint was not runnable locally (no JDK/SDK/adb); prior Android CI at `fdbdfd5` passed and Android source was unchanged in this continuation. [Phone CI 46918304984](https://github.com/DROBON/STG/actions/runs/46918304984) passed at `47b02602393dd313a750f7aa3ffe94e1a57d198d`.

## Candidate-series sprint traceability

| Requirement | Implemented and tests | Limits / remaining |
|---|---|---|
| Observation/candidate tracking | Existing bridge → tracker creates bounded visual-slot references and observation tail; tests cover continuity, coalescing, reset, maximum size, scope/OTC switch and no stored estimate | Count/segment are unverified client claims; slots are not candles, chronology or closure; no backend pixels. Android-to-backend fixtures are synthetic, not a device. |
| Evidence and indicators | Explicit screen evidence matrix blocks validated research; offline CSV technical snapshots carry row refs, claim/source/freshness/timeframe/version; causal/prefix and gap tests | No trusted live candle/time/closure producer, no eligible live indicator inputs, no verified outcome. |
| Pattern/zone/MTF | Existing imported-data generic range lifecycles, pivot proxies and unverified MTF remain isolated and covered by prior replay/history tests | Pattern-specific causal lifecycle, independently validated zones and live MTF are not complete. No institutional supply/demand claim. |
| Persistence/dashboard | New default-off separate UNKNOWN-only diagnostic transition history; dedup, restart, concurrent writes, rollback, backup/recovery, auth, OTC and frontend-forgery tests; display labels BLOCK/UNKNOWN | No screen prices/candles persisted; diagnostic history is plaintext, bounded and incomplete, not verified history/audit. Account remains unverified. |
| Verification | 286 Python tests, four frontend suites; [phone CI](https://github.com/DROBON/STG/actions/runs/46895335596); [Android CI](https://github.com/DROBON/STG/actions/runs/46894580376) 66 Kotlin tests/build/lint/artifact verification | One earlier transient TLS EOF on oversized-body test followed by successful targeted/full runs. No physical device/source/security/performance evidence; K3 and Batch A OPEN. |

## Integration enforcement sprint coverage

| Stage | Implemented/tested | Limit or remaining work |
|---|---|---|
| Android to loopback | Existing consented capture/guard attaches optional segment, frame, generation, monotonic time and count; bounded contract and same-frame response policy, synthetic Kotlin tests and [Android CI](https://github.com/DROBON/STG/actions/runs/46890090650) | No actual device scheduling, privacy or broker verification; no image/geometry coordinates sent. |
| Bridge to tracker | Synthetic Android-format State and actual HTTPS fixtures, malformed/replayed/stale frames, context and OTC switches, queue gaps, restart, rescan cancellation; 275 Python tests and [phone CI](https://github.com/DROBON/STG/actions/runs/46890090721) | Claims only; no independent geometry/candle validation; matching cannot prove identity or closure. |
| Eligibility, research, history, UI | Screen handler gates response-only unconfirmed shapes, blocks indicators/pattern lifecycle/zones/MTF/history, HTTP test verifies research history writers not called, dashboard tests render actual synthetic backend response and reject forgery | No validated live series, pattern-specific causal live lifecycle, indicator/zone/MTF execution or scoped opt-in screen diagnostic persistence. Existing historical research is a separate import path, not verified live data. |
| Safety and external | WAIT/BLOCK, 28 gates, normal-only screen lease, no live account assignment or persisted prices | Genuine K3, authorized source, independent account identity, physical device, performance and independent security review remain open. |

## Latest geometry continuity coverage

| Area | Evidence | Remaining |
|---|---|---|
| Android transient association | `ChartLayoutGuardTest`: unanchored segment, valid wick expansion and color flip, skip/replay/bad time/age, shape shrink/open change, scope switch, invalid geometry and reacquisition; [Android CI](https://github.com/DROBON/STG/actions/runs/46887522504) passed 64 Kotlin tests, debug build, lint and artifact verification | Synthetic only; strict checks may reject legitimate movement; matching cannot prove identity, scale, time, closure or freshness. Android capture scheduling and device behavior unverified. |
| Cross-component live pipeline | Existing one-frame estimate/shape tests and 267 local Python tests plus four frontend suites pass | New multi-frame segment is local only, not bridged to tracker or indicators, pattern lifecycle, zones, MTF, account-partitioned persistence or dashboard research; no end-to-end multi-frame evidence. |
| Safety | Existing OTC restrictions, 28 gates and WAIT/BLOCK remain; no changes to K3 authorization | No trusted source or genuine K3, account verification, physical-device, independent security or forward-performance evidence. Batch A OPEN. |

## Batch A live observation sprint traceability

| Requirement | Current integration and evidence | Status / remaining gap |
|---|---|---|
| Authorized observation → research | With separate metadata and estimate consent, Android submits one estimated OHLC frame to the lease-bound unanchored tracker and existing single-candle shape rules; the immediate HTTPS response is UNCONFIRMED/BLOCK and Android accepts only a same-frame bounded count. The dashboard shows current claim/UNKNOWN and blocked history status, not prices or research. `test_screen_bridge.py`, `test_local_bridge.py`, `BridgeResponsePolicyTest.kt`, `test-dashboard.js` exercise this path with synthetic inputs, including an estimate/OTC-switch race. | PARTIAL: no independently anchored time, verified candle closure or continuity; no indicator, lifecycle, MTF, history or dashboard research path for live screen estimates. No device end-to-end verification. |
| Intervening frame invalidation | Android retires pending diagnostic work on invalid frames, OCR UNKNOWN/FAILED, target ineligibility or market changes; backend cancels ticket/refuses sampled-unknown baseline. OCR provider outputs are checked for frame/time, age, typed value, confidence and crop bounds. A monotonic-age watchdog clears stale local frames and forces a fresh generation. The anchored-claim tracker keeps its accepted candle-start watermark across invalidation, with ABA and future-poison tests. Kotlin policy, synthetic bridge and HTTPS tests cover the intended contract. | PARTIAL: the anchored tracker is not connected to Android; watchdog scheduling, network cancellation and capture lifecycle require device verification; lease stop is best effort. |
| OTC live isolation | Existing NORMAL-only lease and Android inspection policy; synthetic screen test switches to OTC and rejects old/new lease. | PARTIAL: labels and target source are not independently authenticated; isolated legacy OTC research remains. |
| Encrypted backup recovery | Existing optional AES-GCM CMS backups and SQLite validation; `test_encrypted_history_backup.py` covers wrong key, tampering, incompatible database, legacy version, account partitions and simulated failed publication for seal and unseal. | PARTIAL: no live database encryption, author authentication, secure erasure or independent audit; power-loss/physical-device recovery not tested. |
| MTF provenance | Offline comparison is labelled as unconfirmed claimed timeframes in UI and documentation; existing replay and persistence tests cover causal alignment and disagreement. | PARTIAL: distinct CSVs and labels do not prove independent or verified timeframes; no live MTF comparison. |

## Master continuation traceability (baseline `f47852a`)

Status is for the complete requirement, not merely existence of a unit-tested helper. Live outputs remain WAIT/BLOCK.

### Release mission batches — fixed-weight closure inventory

Eighteen equally weighted whole-requirement groups: A1–A5, B1–B7 and C1–C6. Score one only when the **entire group** is complete and verified in the relevant dimension; all other states score zero. Thus PARTIAL is not treated as a fractional verified completion. This strict closure score is not a measurement of how much code has been written or a forecast of remaining effort. Batch B/C are carried forward from prior work; the present mission has not passed the required Batch A closure gate, so no new Batch B/C implementation is claimed.

| Group | Status | Current code/test evidence and missing work |
|---|---|---|
| A1 Candle engine | PARTIAL | `ScreenCandleTracker`, `ChartLayoutGuard`, `ScreenCaptureService.kt` and `BackendBridge.kt` synchronize same-frame UNANCHORED/UNKNOWN/INVALID diagnostics; synthetic tracker, screen bridge and Kotlin policy tests. Claims only; no Android anchoring, verified closure/scale or device proof. |
| A2 Indicators | PARTIAL | `indicators.py`, `test_indicators.py`, NORMAL replay: causal historical indicators only; no verified live integration. |
| A3 Patterns | PARTIAL | Existing causal shape detectors now feed generic historical range-based creation/retest/invalidation/expiry, opt-in SQLite and scoped replay/HTTPS/UI/backup tests (`test_pattern_history.py`); not pattern-specific validation or live lifecycle. |
| A4 Structure/zones | PARTIAL | Prior-pivot support/resistance and clearly labelled supply/demand proxies now have historical unconfirmed lifecycle and scoped SQLite, dashboard and backup (`test_zone_history.py`, HTTPS/UI). Independently supplied timeframe comparisons have persistent historical disagreement episodes. Calibrated zone models, actual supply/demand identification, live verified context and full end-to-end source integration remain absent. |
| A5 Early prediction | PARTIAL | `early_research.py`, `EarlyResearchHistory`, `test_early_history.py`, `test_context_hypotheses.py`, HTTPS/UI: account-scoped imported-bar CREATED/INVALIDATED/EXPIRED events, contextual hints and migration tests. No live lifecycle or verified outcomes; hints not persisted; optional MTF body comparison is unconfirmed. |
| B1 Account isolation | PARTIAL | research history and scoped HTTPS tests; unverified live identity and end-to-end isolation absent. |
| B2 28 gates | PARTIAL | gate audit and synthetic tests; trusted producers and policy absent. |
| B3 K3 | PARTIAL | diagnostic ticket tests only; genuine final acquisition absent. |
| B4 Signal lifecycle | PARTIAL | WAIT lifecycle only; no directional publisher. |
| B5 Signal checker | PARTIAL | hypothetical outcomes only; no verified signal or outcome issuer. |
| B6 News/risk | PARTIAL | manual preview, `test_risk_controls.py`; no verified news or actual account loss tracking. |
| B7 Statistics | PARTIAL | research walk-forward; no verified forward performance or calibrated probabilities. |
| C1 Android workflow | PARTIAL | Android capture and WAIT bridge; no end-to-end source-confirmed analysis. |
| C2 Dashboard/backend | PARTIAL | local TLS and research UI/HTTPS tests; no source-verified full workflow. |
| C3 Storage | PARTIAL | SQLite history and non-overwriting snapshot CLI/tests; no full import/export and recovery workflow. |
| C4 Security | PARTIAL | authentication/bounds and synthetic tests; independent review/device assessment absent. |
| C5 Testing | PARTIAL | Python/Node and prior Android CI; no device/E2E, release build and full validation. |
| C6 Publishing | PARTIAL | prior debug artifact and guides; no release signing, release build validation or publication authorization. |

The binary complete-group closure count is **0/18 (0%)** for full implementation, integration and comprehensive automated verification; all 18 groups have partial code and tests. The denominator is intentionally coarse and does not mean no features exist. Physical-device verification, source/Quotex compatibility, forward performance and independent security review are **EXTERNAL_BLOCKED/NOT VERIFIED** rather than numerical estimates. Overall release status: **NOT_READY**.

| Requirement | Status | Current code | Existing tests | Missing integration / evidence |
|---|---|---|---|---|
| A Anchored Android tracker | PARTIAL | `ScreenCaptureService.kt`, `ScreenPriceEstimate.kt`, `ChartLayoutGuard`, `candle_intelligence.ScreenCandleTracker` | `test_screen_candle_tracker.py`, `ChartLayoutGuardTest.kt`, Kotlin capture policies | Geometry guard rejects detected changes, not proof of chart/scale identity; Android continuity/closure and device validation still absent. |
| B Demo/Real isolation | PARTIAL | `detection_history.ResearchOutcomeHistory`, personal replay, `local_bridge.py`, `history.js` | `test_research_outcome_history.py`, HTTPS and UI tests | Outcome HTTP and database reads default to UNKNOWN and reject unscoped all-account reads; conflicting labelled CSV rejects before calculation; live Android and legacy observation/WAIT records UNKNOWN; selection is not authentication. |
| C 28 trusted gates | PARTIAL | `critical_gates.py`, `gate_evaluation.py`, `evidence_provenance.py`, [per-gate audit](gate-evidence-audit.md) | `test_gate_evaluation.py`, `test_evidence_provenance.py` | Rules exist; trustworthy evidence issuers/policies and live publisher absent. |
| D K3 | PARTIAL | `local_bridge.py` rescan, `DiagnosticRescan.kt` | `test_screen_bridge.py`, Kotlin rescan tests | Ticket is diagnostic only; no independently fresh, source-authenticated atomic candidate acquisition. |
| E Early predictions | PARTIAL | `early_research.py`, `EarlyResearchHistory`, personal CSV replay | `test_early_research.py`, `test_early_history.py`, `test_context_hypotheses.py`, HTTPS and frontend tests | Offline-only immutable snapshots and replay transitions; contextual hints have no persistence, live lifecycle, calibrated probability or verified forward outcomes. |
| F Signal checker | PARTIAL | `decision_lifecycle.py`, `detection_history.py` | `test_decision_lifecycle.py`, history tests | WAIT and hypothetical aggregates only; no confirmed signal or verified outcome producer. |
| G Patterns/zones | PARTIAL | `pattern_research_lifecycle.py`, `pattern_history.py`, `zone_research_lifecycle.py`, `zone_history.py`, replay/dashboard | `test_chart_pattern_shapes.py`, `test_pattern_history.py`, `test_zone_history.py`, HTTPS/Node | Generic unconfirmed historical lifecycles persist for emitted shapes and prior-pivot zones/proxies; calibrated pattern-specific validation, true supply/demand and live lifecycle remain absent. |
| H News/volatility/risk | PARTIAL | `risk_controls.py`, `indicators.py`, dashboard | `test_risk_controls.py`, `test-risk-preview.js` | Manual data and preview only; no verified complete calendar, real loss history or session enforcement. |
| I Statistics/validation | PARTIAL | `dual_market_research.py`, `early_research.py`, `detection_history.py` | `test_dual_market_research.py`, `test_early_research.py` | Hypothetical walk-forward only; no verified account performance/calibration/forward sample. |
| J Backup/restore | PARTIAL | `history_backup.py` CLI, existing SQLite histories | `test_history_backup.py` and `test_encrypted_history_backup.py`: CLI, WAL, integrity, account partition, corruption, legacy formats and interrupted publication | Optional encrypted envelopes and plaintext snapshots into new private filenames; no live database encryption, author authentication, in-place merge, account-specific export, secure erasure or multi-database atomicity. |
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
