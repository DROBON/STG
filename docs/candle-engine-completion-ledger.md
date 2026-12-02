# Candle engine completion ledger

## Personal Real-Forex scope update (supersedes earlier dual-market product policy)

The personal dashboard/CLI now rejects OTC and requires an explicit Demo/Real **user claim** for historical research. The backend refuses OTC screen leases and Android refuses OTC pixel inspection even if a legacy opt-in is sent. Historical outcomes can be filtered by account claim; old rows migrate as UNKNOWN, and a row with an explicit conflicting account is rejected. This is not account authentication: Android live observations and existing detection/WAIT histories have UNKNOWN account context. Source and instrument availability remain unverified; no CALL/PUT. Retained `dual_market_research.py` still supports isolated legacy OTC research when invoked directly, including hypothetical walk-forward, and legacy UNKNOWN history can contain OTC. It is not called for OTC by the personal API/CLI. Full repository-level removal of every legacy OTC prediction capability is NOT claimed.

| New personal requirement | Status | Implementation / remaining gap |
|---|---|---|
| Demo/Real isolation | PARTIAL | Personal historical research and hypothetical history keyed/filtered by user claim, legacy UNKNOWN; live Android/WAIT history does not carry verified account, no verified account statistics or account authentication. |
| Real-only enforcement | PARTIAL | Dashboard and CLI reject OTC, backend rejects OTC screen leases, Android rejects OTC pixels; direct legacy library OTC research remains and account/market identity is unverified. |
| Technical analysis | PARTIAL | NORMAL-claim historical replay computes bounded causal EMA 9/20/50/200, RSI, MACD, ATR, ADX, Bollinger with warmups; no verified live inputs or confirmed setup. |
| Manual news/risk | PARTIAL | In-memory manual CSV/position and limit preview, requires explicit account and NORMAL candidate; news coverage always UNKNOWN, no real-account outcome tracking, session limits or trusted event source. |
| Early prediction | NOT_IMPLEMENTED | No working prediction lifecycle, forward outcomes or calibration; experimental walk-forward remains unverified hypothetical research. |
| Confirmed setup, K3, checker | PARTIAL | 28 existing gates and diagnostic ticket are WAIT-only; no trusted source, final acquisition, directional publication or real outcome issuer. |

## Earlier QxBroker/dual-market upgrade (historical research, superseded product scope)

| Feature ID | Status | Existing/new location | Missing requirement / next action | Tests or verification / blocker |
|---|---|---|---|---|
| TARGET | EXTERNAL_BLOCKED | `MarketAccessibilityService.kt`, `ChartCompatibility.kt` | No independently verified QxBroker package/header, chart or device; user config only | Kotlin synthetic policy tests; no TECNO LJ8 |
| CAPTURE | IMPLEMENTED_NOT_VERIFIED | `ScreenCaptureService.kt`, `ScreenObservationPolicy.kt`, `FrameHealth.kt` | Consent-based, user crop/colors, frame IDs, uniform-region warning, OTC pixel inspection now excluded and conservative repeated-sample warning; no actual chart detection or exact OHLC | Kotlin synthetic tests; permission/lifecycle require physical device |
| OCR | IMPLEMENTED_NOT_VERIFIED | `LocalTextOcr.kt`, `OcrProvider.kt`, `ScreenCaptureService.kt` | Opt-in ML Kit numeric, market-header and timeframe regions; strict confidence/bounds/parser policy; results remain unverified and device recognition is untested | Numeric-format/confidence policy unit tests; actual recognizer/device not tested; SDK may send metrics on opt-in |
| SOURCE | EXTERNAL_BLOCKED | `providers.py`, `market_data.py` | Default unavailable; existing Twelve Data research adapter requires key and is not QxBroker-compatible or connected | Provider parser tests only; no verified authorized free broker feed |
| REAL | PARTIAL | `dual_market_research.py` | Isolated unverified NORMAL import and common shape analysis; no verified model/live data | Python synthetic and authenticated endpoint tests; no live result |
| OTC | PARTIAL | `dual_market_research.py` | Isolated unverified OTC input, prior descriptive stats; no calibration, validated outcomes or real dataset | Python synthetic isolation/gap/no-lookahead tests; no broker OTC sample |
| GATES | PARTIAL | `critical_gates.py`, `gate_evaluation.py`, `local_bridge.py` | 28 condition rules with bounded, timestamped evidence and explicit policy; bridge supplies unverified header, screen and optional unanchored candle claims and WAIT. Actual verified evidence producers, approved thresholds and full live qualification/rescan absent; evaluator does not authenticate evidence or authorize signals | Individual synthetic PASS/FAIL/UNKNOWN tests for all 28, policy/NA and HTTPS spoofing regressions; CI in checkpoint; no broker validation |
| CONTEXT | PARTIAL | `candle_intelligence.py` | Prior-confirmed pivots, heuristic BOS/CHoCH shapes, failed breaks, pivot clusters and relative range regime; not calibrated or verified | Synthetic causal tests; no broker/device evidence |
| CANDLE_EXTRACTION | PARTIAL | `ScreenCandleExtractor.kt`, `ScreenPriceEstimate.kt`, `ScreenCaptureService.kt`, `candle_intelligence.ScreenCandleTracker` | User-claimed scale one-frame Android estimate; backend tracker checks claimed timestamps, identity, multi-frame evolution, interval and scale changes; Android estimated OHLC reaches the tracker in unanchored mode with UNKNOWN timeframe/identity/closure; no stable candle tracking, verified OHLC/close or automatic recalibration | Kotlin and Python synthetic tests, tracker-to-gate UNKNOWN test; no chart/device proof |
| FRAME_TRACE | PARTIAL | `ScreenCaptureService.kt`, `local_bridge.py` | Opt-in revision/lease-bound frame metadata and optional one-response unverified OHLC claim reach gates; no pixels/OCR text, timestamped candle tracker or persistent audit | [Android CI](https://github.com/DROBON/STG/actions/runs/46794967260); runtime lifecycle not tested |
| RESCAN | PARTIAL | `DiagnosticRescan.kt`, `ScreenCaptureService.kt`, `VersionedState.kt` | Local OCR/geometry diagnostic and lease-bound newer-frame all-gate re-evaluation under revision lock, always WAIT; no full OCR/geometry comparison at backend, timeframe/scale/candle identity validation or pre-signal publication path | Synthetic Kotlin/race tests; device validation absent; see latest checkpoint for CI |
| HISTORY_OUTCOME | PARTIAL | `detection_history.py`, `decision_lifecycle.py` | Optional private WAIT transitions, unverified detections and hypothetical-only research fold history; no signal/actual outcome history or verified source | Lifecycle/outcome/HTTPS tests; no broker outcomes |
| SIGNAL | PARTIAL | `local_bridge.py`, `BubblePresentation.kt` | WAIT only; no CALL/PUT, final rescan, timing, lifecycle/outcomes | Regression tests; blocked on verified data and qualification |
| REPLAY | PARTIAL | `candle_intelligence.py`, `dual_market_research.py`, `frontend/candle-replay.js` | Bounded offline research with experimental past-only fit and hypothetical candle outcomes; idealized next-open assumption, not validated broker performance | Synthetic unit/HTTPS/Node tests, future mutation/append, gaps and exclusions; no verified performance claim |
| SECURITY | PARTIAL | `local_bridge.py`, Android capture service | Local HTTPS/session, opt-in screen capture, no image storage/upload; Android/window-switch races remain | Controlled HTTPS tests; no security audit or device verification |
| BUILD | IMPLEMENTED_NOT_VERIFIED | Android workflow and checkpoint | Local sandbox lacks Java/SDK/adb; Android CI built and ran tests/lint for `fe5fe25da2bac28292ac0f9c6f555583611a9d1c`; no device test | [Android CI](https://github.com/DROBON/STG/actions/runs/46852966690), 48 tests and lint; debug artifact verified on runner |

## 2026-12-01 requested A–P coding closure inventory

Status is for each **whole requested module**, not a claim that all its subrequirements have been met. `PARTIAL` means working pieces exist but requested functionality is missing; external validation is listed independently. Evidence is synthetic unless specified. No module is counted complete simply because a stub or an inventory exists.

| Requirement | Status | Evidence / remaining software work |
|---|---|---|
| A Scanner | PARTIAL | MediaProjection, frame identity/health and lifecycle guards; reliable chart detection/duplicate coverage and end-to-end processing incomplete. |
| B OCR | PARTIAL | Opt-in bundled Latin numeric, market and timeframe OCR with confidence/box policy and optional unverified timeframe gate claim; actual recognition, supported app formats and device behavior unverified. |
| C Candle | PARTIAL | Android single-frame estimates reach the tracker in unanchored mode; its anchored multi-frame mode is not connected to Android and cannot verify time/closure or automatically recalibrate. |
| D Data | PARTIAL | Research adapter, normalization and unverified provenance; no authorized verified broker-connected feed/integrity path. |
| E Pattern | PARTIAL | Several causal unconfirmed pattern shapes; comprehensive patterns and confirmation lifecycle absent. |
| F Structure | PARTIAL | Delayed pivots and heuristic structure/BOS/CHoCH; complete retest and validated regimes absent. |
| G Zone | PARTIAL | Prior pivot clusters/touch geometry; full zone lifecycle, strength and retest invalidation absent. |
| H Real | PARTIAL | Isolated unverified research engine; end-to-end verified live analysis missing. |
| I OTC | PARTIAL | Isolated unverified research/statistics; independent calibration and live analysis missing. |
| J Gates | PARTIAL | All 28 conditional rules have synthetic individual tests and bridge WAIT-only integration; authentic evidence producers, approved policies and live qualification are missing. |
| K Rescan | PARTIAL | Two-observation local OCR/geometry diagnostic and revision-locked UI commit; no complete final atomic frame/OCR/candle/gate rescan. |
| L Signal | PARTIAL | WAIT decisions have IDs, expiry/invalidation and optional transition history; timeframe, directional eligibility and complete evidence references absent. |
| M History | PARTIAL | Optional private unverified detections, WAIT transition history and hypothetical-only research summaries; actual signal and verified/observational outcome history absent. |
| N Backtest | PARTIAL | Experimental candle-only expanding-prefix fit and hypothetical out-of-sample counts, no authentic sample or broker validation; limited two-rule family, optimistic fills. |
| O Integration | PARTIAL | Authenticated research replay to dashboard, live bridge WAIT only; opt-in metadata/one-frame estimate reaches the unanchored tracker and gates; OCR text, anchored tracker, final rescan and results integration missing. |
| P Security | PARTIAL | Opt-in capture, local HTTPS/auth, privacy and origin tests; on-device lifecycle/security verification and complete end-to-end hardening still needed. |

No whole A–P module is `COMPLETE_VERIFIED` under this inventory; all remain PARTIAL. This is a strict equal-module completion count, not a percentage of lines implemented or externally validated. No claim of 100% software or trading readiness. Physical device/chart/OCR and authorized broker/market data validation are external blockers, not substitutes for the explicitly listed software work.

## Requirement-level evidence for this continuation

These IDs partition the A–P scope into **32 scoped requirements**. `COMPLETE_VERIFIED` applies only to the precisely stated software behavior and its automated evidence, not source authenticity, device validation or a whole module. `IMPLEMENTED_NOT_VERIFIED` includes device and production validation not performed. Grouped requirements marked PARTIAL contain remaining missing sub-behaviors.

| ID | Scoped requirement | Status | Evidence / remaining work |
|---|---|---|---|
| A1 | Explicit capture permission and lifecycle | IMPLEMENTED_NOT_VERIFIED | MediaProjection, pause/stop/revocation code; needs device verification. |
| A2 | Multi-frame freshness, duplicate/stale/invalid detection | PARTIAL | Capture/frame health and diagnostic recheck preserve frame/clock watermarks across resets and reject malformed-frame replay; bridge revokes header/screen claims on observed expiry or clock rollback and requires a later event. Genuine frame/source timestamps and device behavior remain unverified. |
| B1 | Opt-in numeric OCR and crop policy | IMPLEMENTED_NOT_VERIFIED | ML Kit, confidence/box parser tests; recognizer/device not tested. |
| B2 | OCR market and timeframe | IMPLEMENTED_NOT_VERIFIED | Per-session opt-in ML Kit field crops and bounded typed parsing; mismatch with accessibility discards frame; optional separately opted-in timeframe claim reaches WAIT gate. Only explicit pair/type and 1/3/5/15/30/60/240-minute or 4-hour text formats supported; no device or broker validation. |
| C1 | Unverified single-frame screen price estimate | IMPLEMENTED_NOT_VERIFIED | User scale/geometry tests, unverified output; real chart untested. |
| C2 | Multi-frame candle tracking and stable identity | PARTIAL | `ScreenCandleTracker` checks supplied claims and invalidates inconsistent sequences; opt-in Android estimates now reach its unanchored mode without retaining prices, but the Android path supplies no candle identity/time/scale and cannot establish continuity. |
| C3 | Screen candle interval, timestamp and closure | PARTIAL | Claimed intervals and repeated closure claims checked in tracker; actual screen timestamps/verified closure cannot be derived safely from present observations. |
| C4 | Imported CSV OHLC and order validation | COMPLETE_VERIFIED | `candle_intelligence.py` validation and `test_candle_intelligence.py`; validity does not verify provenance. |
| C5 | Scale recalibration and continuity invalidation | PARTIAL | One-use Android manual scale; backend tracker invalidates changed scale claim, but cannot detect automatic chart rescaling or recalibrate from live pixels. |
| D1 | Separate unverified NORMAL/OTC import state | COMPLETE_VERIFIED | `dual_market_research.py`, `test_dual_market_research.py`; market labels remain claims. |
| D2 | Authorized compatible live source | EXTERNAL_BLOCKED | No verified free authorized broker-compatible feed supplied. |
| D3 | QxBroker identity/chart compatibility validation | EXTERNAL_BLOCKED | No independently verified target or consented device. |
| E1 | Causal patterns and confirmation | PARTIAL | Descriptive shapes plus next-bar unverified follow-through/opposing-cross relations, using only past bars; comprehensive pattern and validated confirmation lifecycle absent. |
| F1 | Structure, trend, BOS/CHoCH and retest | PARTIAL | Delayed pivots/heuristics exist; lifecycle/validation incomplete. |
| G1 | Zones, strength, break and retest | PARTIAL | Prior-pivot clusters include unverified current close-cross/touch/retest shapes; complete durable zone lifecycle, strength and validation missing. |
| H1 | Real live analysis pipeline | PARTIAL | Isolated unverified research only. |
| I1 | OTC live analysis and separate calibration | PARTIAL | Isolated unverified research only, no calibrated model. |
| J1 | All 28 live gate evaluators, evidence and tests | PARTIAL | `gate_evaluation.py` has 28 condition rules and individual synthetic tests; `evidence_provenance.py` checks per-gate header provenance/context and issues only CLIENT_CLAIM for two header claims; screen metadata, one-response estimated candle and separately opted-in OCR timeframe claims remain unverified; no trusted issuer, independent expected timeframe, approved policies or signal authorization. |
| K1 | Consecutive OCR/geometry diagnostic recheck | IMPLEMENTED_NOT_VERIFIED | `DiagnosticRescan.kt` synthetic fixtures; runtime and device not verified, always WAIT. |
| K2 | Atomic revision-bound diagnostic UI commit | IMPLEMENTED_NOT_VERIFIED | `VersionedState.ifCurrent`, `ScreenCaptureService.publishFrame`, concurrency tests; device not verified; not a signal publisher. |
| K3 | Final pre-signal rescan and all gate reevaluation | PARTIAL | Lease-bound single-use diagnostic ticket requires the latest frame's client-claimed acquisition time strictly after ticket issue and re-evaluates all gates under the State lock; delayed pre-ticket frames, replay, expiration and revisions fail closed. Android can request it. Client clock is untrusted; no independent fresh-source acquisition, matching OCR/geometry/scale/candle/timeframe/closure, trusted source or directional publication; this is not a final pre-signal rescan. |
| L1 | Local bridge never emits CALL/PUT | COMPLETE_VERIFIED | `local_bridge.State`, HTTPS/WAIT regression tests; no claim about real broker connection. |
| L2 | Directional signal lifecycle, expiry and invalidation | PARTIAL | `decision_lifecycle.py` assigns WAIT IDs and handles revision/market/expiry/clock invalidation; optional transactional private WAIT history. No timeframe, eligibility, actionable signal or publisher. |
| M1 | Private unverified detection observations | PARTIAL | Opt-in SQLite detection history and separate WAIT transition history; bounded retention removes whole decision groups from storage. Bounded recent reads can show only a slice. No full signal history. |
| M2 | Signal history and verified/unverified outcomes | PARTIAL | Opt-in private research history stores only hypothetical fold aggregates with unverified CSV fingerprint/claims and a local corruption checksum. Filtering distinguishes categories; no issuer for verified broker, observational or unknown outcomes, no actual signal history. |
| N1 | Candle-only research walk-forward | IMPLEMENTED_NOT_VERIFIED | Synthetic no-lookahead and HTTPS tests, hypothetical idealized fills only; no valid broker samples. |
| O1 | Authenticated research endpoint leaves live state WAIT | COMPLETE_VERIFIED | HTTPS endpoint isolation and authorization regressions in `test_local_bridge.py`. |
| O2 | Android-to-backend analysis/gates/rescan/history pipeline | PARTIAL | Separately opted-in screen metadata and a one-frame estimate reach the unanchored tracker and WAIT gate evaluation over pinned loopback; a later-frame diagnostic re-evaluation returns WAIT to Android. No pixel/OCR-text transport, anchored tracker, full analysis, final rescan or outcome integration. Synthetic HTTPS tests only; no Android-device end-to-end test. |
| P1 | Loopback HTTPS, auth, bounds and origin checks | IMPLEMENTED_NOT_VERIFIED | HTTPS/security regressions include strict event fields, duplicate Host/token/length and JSON key rejection, bounded request framing and forged evidence rejection; no independent security audit. |
| P2 | OCR privacy, consent and resource cleanup | IMPLEMENTED_NOT_VERIFIED | Explicit opt-in and bundled SDK; Google SDK may send metrics, needs runtime device/network check. |
| P3 | Old backend observation rejected after accepted update | COMPLETE_VERIFIED | Generation, per-event revision and `StateTests` including concurrent same-market refresh; no atomic signal commit implied. |
| P4 | Android cancellation, switch and publication race hardening | PARTIAL | Revision-locked diagnostic commit and lifecycle guards; end-to-end/device race testing missing. |

**Count: 5/32 COMPLETE_VERIFIED** for the narrowly scoped requirements C4, D1, L1, O1, P3. This count does not imply the other 27 are entirely absent, nor that a module, broker feed, device or trading capability is verified.

Historical entries below describe earlier policy/CI snapshots and are not current OTC research rules.

- **Done:** unverified local historical CSV replay, bounded cycle accounting, Decimal OHLC microstructure, selected unconfirmed candle patterns, prior-only sequence statistics, delayed swing confirmation and simple price-action context. Authenticated local dashboard import is isolated from current bridge/overlay and cannot produce live directions. Explicit OTC import rejection; live OTC bubble says blocked and remains WAIT.
- **Done:** 61 local Python tests (0 failed/skipped), three controlled Node suites, backend CI and Android CI (9 Android tests, 0 failed/skipped). Third-party historical sample processed as unverified, with no live or broker claim. APK/CI details are in the implementation checkpoint; no physical-device validation.
- **Partial:** cycle accounting covers only the supplied interval; large gaps are rejected, not silently filled; no trading-calendar awareness or persistent cycle store. Gate records for analyzed rows cover only a limited subset, not a full production qualification system. The dashboard provides replay; it is not a full scanner/settings/backtest/performance application.
- **Not implemented:** pattern completeness, confirmation lifecycle and all requested patterns; full swing market-structure/zone system; multi-timeframe, pattern similarity, quality score, adaptive monitoring, verified live data and market detection, candle-only signal decisions/lifecycle/outcome/backtest/forward tracking, signal history or notification, import persistence/export/restore, complete Android screens, physical-device testing.
- **Blockers:** no authorized verified Quotex-compatible free live feed, no verified package/view ID or device, and sandbox lacks Android build toolchain. CI evidence and any remaining download limitation are recorded in the checkpoint; no mock data substitutes for these requirements.
- **Next:** independently verify source permissions, identity and actual prices on a consented device; add calendar-aware persistent cycles and a prior-only candle-specific backtest with outcome accounting; build atomic generation-bound qualification/publish only after validation; complete UX and device testing.
