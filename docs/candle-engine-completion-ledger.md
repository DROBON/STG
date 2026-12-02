# Candle engine completion ledger

## Current QxBroker/dual-market upgrade (supersedes earlier OTC-exclusion policy)

| Feature ID | Status | Existing/new location | Missing requirement / next action | Tests or verification / blocker |
|---|---|---|---|---|
| TARGET | BLOCKED | `MarketAccessibilityService.kt`, `ChartCompatibility.kt` | No independently verified QxBroker package/header, chart or device; user config only | Kotlin synthetic policy tests; no TECNO LJ8 |
| CAPTURE | IMPLEMENTED_NOT_DEVICE_VERIFIED | `ScreenCaptureService.kt`, `ScreenObservationPolicy.kt`, `FrameHealth.kt` | Consent-based, user crop/colors, frame IDs, uniform-region warning, opt-in OTC geometry and conservative repeated-sample warning; no actual chart detection or exact OHLC | Kotlin synthetic tests; permission/lifecycle require physical device |
| OCR | IMPLEMENTED_NOT_DEVICE_VERIFIED | `LocalTextOcr.kt`, `OcrProvider.kt`, `ScreenCaptureService.kt` | Bundled ML Kit Latin numeric-label crop recognition; confidence filter and bbox; not verified price/OHLC, pair/timeframe OCR absent | Numeric-format/confidence policy unit tests; actual recognizer/device not tested; SDK may send metrics on opt-in |
| SOURCE | BLOCKED | `providers.py`, `market_data.py` | Default unavailable; existing Twelve Data research adapter requires key and is not QxBroker-compatible or connected | Provider parser tests only; no verified authorized free broker feed |
| REAL | PARTIAL | `dual_market_research.py` | Isolated unverified NORMAL import and common shape analysis; no verified model/live data | Python synthetic and authenticated endpoint tests; no live result |
| OTC | PARTIAL | `dual_market_research.py` | Isolated unverified OTC input, prior descriptive stats; no calibration, validated outcomes or real dataset | Python synthetic isolation/gap/no-lookahead tests; no broker OTC sample |
| GATES | PARTIAL | `critical_gates.py` | 28-entry inventory; detects gaps/invalid rows, missing shape and OTC uncalibrated condition; other critical claims remain UNKNOWN; adds unverified candle row/time evidence and explicit absent frame; live gates/final rescan absent | Python malformed, NA, UNKNOWN, FAIL and evidence tests; [bridge CI](https://github.com/DROBON/STG/actions/runs/46794443332); no live validator |
| CONTEXT | PARTIAL | `candle_intelligence.py` | Prior-confirmed pivots, heuristic BOS/CHoCH shapes, failed breaks, pivot clusters and relative range regime; not calibrated or verified | Synthetic causal tests; no broker/device evidence |
| CANDLE_EXTRACTION | PARTIAL | `ScreenCandleExtractor.kt`, `ScreenPriceEstimate.kt`, `ScreenCaptureService.kt` | Pixel geometry, one-frame opt-in user-claimed linear scale and `SCREEN_ESTIMATED` OHLC; unknown candle close/time; no verified OHLC or synchronization | Kotlin synthetic geometry/scale tests; [Android CI 46796125708](https://github.com/DROBON/STG/actions/runs/46796125708); no chart/device proof |
| FRAME_TRACE | PARTIAL | `ScreenCaptureService.kt` | Ephemeral frame ID/time/crop size; no OCR-to-bridge/candle causal pipeline, no persistent audit | [Android CI](https://github.com/DROBON/STG/actions/runs/46794967260); runtime lifecycle not tested |
| RESCAN | NOT_IMPLEMENTED | `ScreenCaptureService.kt`, `critical_gates.py` | No pre-signal rescan or publication path | [bridge CI](https://github.com/DROBON/STG/actions/runs/46794443332), gate UNKNOWN; no device |
| HISTORY_OUTCOME | NOT_IMPLEMENTED | `detection_history.py` | Existing unverified detection history only; no verified signal outcome history | Existing bridge tests; no source/outcomes |
| SIGNAL | BLOCKED | `local_bridge.py`, `BubblePresentation.kt` | WAIT only; no CALL/PUT, final rescan, timing, lifecycle/outcomes | Regression tests; blocked on verified data and qualification |
| REPLAY | PARTIAL | `candle_intelligence.py`, `dual_market_research.py`, `frontend/candle-replay.js` | Bounded offline research with experimental past-only fit and hypothetical candle outcomes; idealized next-open assumption, not validated broker performance | Synthetic unit/HTTPS/Node tests, future mutation/append, gaps and exclusions; no verified performance claim |
| SECURITY | PARTIAL | `local_bridge.py`, Android capture service | Local HTTPS/session, opt-in screen capture, no image storage/upload; Android/window-switch races remain | Controlled HTTPS tests; no security audit or device verification |
| BUILD | IMPLEMENTED_NOT_DEVICE_VERIFIED | Android workflow and checkpoint | Local sandbox lacks Java/SDK/adb; Android CI built and ran tests/lint for `a7a516f48f0f1934f3aab93a74d1b9b7e785474d` | [Android CI](https://github.com/DROBON/STG/actions/runs/46794967260), 27 tests and lint; [bridge CI](https://github.com/DROBON/STG/actions/runs/46794443332), 80 Python and three Node suites. Artifact in checkpoint; no device test |

## 2026-12-01 requested A–P coding closure inventory

Status is for each **whole requested module**, not a claim that all its subrequirements have been met. `PARTIAL` means working pieces exist but requested functionality is missing; external validation is listed independently. Evidence is synthetic unless specified. No module is counted complete simply because a stub or an inventory exists.

| Requirement | Status | Evidence / remaining software work |
|---|---|---|
| A Scanner | PARTIAL | MediaProjection, frame identity/health and lifecycle guards; reliable chart detection/duplicate coverage and end-to-end processing incomplete. |
| B OCR | PARTIAL | Opt-in bundled Latin numeric OCR with confidence/box policy; OCR-based pair/timeframe recognition and full integration missing. |
| C Candle | PARTIAL | Single-frame user-scale OHLC estimates; multi-frame identity, calibration lifecycle and reliable time/closure unavailable. |
| D Data | PARTIAL | Research adapter, normalization and unverified provenance; no authorized verified broker-connected feed/integrity path. |
| E Pattern | PARTIAL | Several causal unconfirmed pattern shapes; comprehensive patterns and confirmation lifecycle absent. |
| F Structure | PARTIAL | Delayed pivots and heuristic structure/BOS/CHoCH; complete retest and validated regimes absent. |
| G Zone | PARTIAL | Prior pivot clusters/touch geometry; full zone lifecycle, strength and retest invalidation absent. |
| H Real | PARTIAL | Isolated unverified research engine; end-to-end verified live analysis missing. |
| I OTC | PARTIAL | Isolated unverified research/statistics; independent calibration and live analysis missing. |
| J Gates | PARTIAL | 28 fail-closed records, only a subset assessed; independent live evaluator and tests for every gate missing. |
| K Rescan | NOT_IMPLEMENTED | No final atomic frame/OCR/candle/gate rescan. |
| L Signal | PARTIAL | WAIT/BLOCK guards exist; directional signal lifecycle, expiry/invalidation and evidence references absent. |
| M History | PARTIAL | Optional private unverified detection history and research replay; signal and verified outcome history absent. |
| N Backtest | PARTIAL | Experimental candle-only expanding-prefix fit and hypothetical out-of-sample counts, no authentic sample or broker validation; limited two-rule family, optimistic fills. |
| O Integration | PARTIAL | Authenticated research replay to dashboard, live bridge WAIT only; Android OCR/candle through gate/rescan/results not connected. |
| P Security | PARTIAL | Opt-in capture, local HTTPS/auth, privacy and origin tests; on-device lifecycle/security verification and complete end-to-end hardening still needed. |

Whole-module `COMPLETE_VERIFIED`: **0/16 (0%)** under this inventory; 15 PARTIAL and 1 NOT_IMPLEMENTED. This is a strict equal-module completion count, not a percentage of lines implemented or externally validated. No claim of 100% software or trading readiness. Physical device/chart/OCR and authorized broker/market data validation are external blockers, not substitutes for the explicitly listed software work.

Historical entries below describe earlier policy/CI snapshots and are not current OTC research rules.

- **Done:** unverified local historical CSV replay, bounded cycle accounting, Decimal OHLC microstructure, selected unconfirmed candle patterns, prior-only sequence statistics, delayed swing confirmation and simple price-action context. Authenticated local dashboard import is isolated from current bridge/overlay and cannot produce live directions. Explicit OTC import rejection; live OTC bubble says blocked and remains WAIT.
- **Done:** 61 local Python tests (0 failed/skipped), three controlled Node suites, backend CI and Android CI (9 Android tests, 0 failed/skipped). Third-party historical sample processed as unverified, with no live or broker claim. APK/CI details are in the implementation checkpoint; no physical-device validation.
- **Partial:** cycle accounting covers only the supplied interval; large gaps are rejected, not silently filled; no trading-calendar awareness or persistent cycle store. Gate records for analyzed rows cover only a limited subset, not a full production qualification system. The dashboard provides replay; it is not a full scanner/settings/backtest/performance application.
- **Not implemented:** pattern completeness, confirmation lifecycle and all requested patterns; full swing market-structure/zone system; multi-timeframe, pattern similarity, quality score, adaptive monitoring, verified live data and market detection, candle-only signal decisions/lifecycle/outcome/backtest/forward tracking, signal history or notification, import persistence/export/restore, complete Android screens, physical-device testing.
- **Blockers:** no authorized verified Quotex-compatible free live feed, no verified package/view ID or device, and sandbox lacks Android build toolchain. CI evidence and any remaining download limitation are recorded in the checkpoint; no mock data substitutes for these requirements.
- **Next:** independently verify source permissions, identity and actual prices on a consented device; add calendar-aware persistent cycles and a prior-only candle-specific backtest with outcome accounting; build atomic generation-bound qualification/publish only after validation; complete UX and device testing.
