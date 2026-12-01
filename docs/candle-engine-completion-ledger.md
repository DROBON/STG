# Candle engine completion ledger

## Current QxBroker/dual-market upgrade (supersedes earlier OTC-exclusion policy)

| Feature ID | Status | Existing/new location | Missing requirement / next action | Tests or verification / blocker |
|---|---|---|---|---|
| TARGET | UNVERIFIED | `MarketAccessibilityService.kt`, `ChartCompatibility.kt` | No independently verified QxBroker package/header, chart or device; user config only | Kotlin synthetic policy tests; no TECNO LJ8 |
| CAPTURE | PARTIAL | `ScreenCaptureService.kt`, `ScreenObservationPolicy.kt`, `FrameHealth.kt` | Consent-based, user crop/colors, opt-in OTC geometry and conservative repeated-sample warning; no actual chart detection or exact OHLC | Kotlin synthetic tests; permission/lifecycle require physical device |
| OCR | BLOCKED | `OcrProvider.kt`, `OcrFieldParser.kt` | Explicit unavailable fallback; parser accepts provided estimates only; no on-device OCR recognizer | Kotlin fallback tests; no installed recognizer, no device validation |
| SOURCE | BLOCKED | `providers.py`, `market_data.py` | Default unavailable; existing Twelve Data research adapter requires key and is not QxBroker-compatible or connected | Provider parser tests only; no verified authorized free broker feed |
| REAL | PARTIAL | `dual_market_research.py` | Isolated unverified NORMAL import and common shape analysis; no verified model/live data | Python synthetic and authenticated endpoint tests; no live result |
| OTC | PARTIAL | `dual_market_research.py` | Isolated unverified OTC input, prior descriptive stats; no calibration, validated outcomes or real dataset | Python synthetic isolation/gap/no-lookahead tests; no broker OTC sample |
| GATES | PARTIAL | `critical_gates.py` | 28-entry inventory; detects gaps/invalid rows, missing shape and OTC uncalibrated condition; other critical claims remain UNKNOWN; live gates/final rescan absent | Python malformed, NA, UNKNOWN, FAIL and evidence tests; no live validator |
| CONTEXT | PARTIAL | `candle_intelligence.py` | Prior-confirmed pivots, heuristic BOS/CHoCH shapes, failed breaks, pivot clusters and relative range regime; not calibrated or verified | Synthetic causal tests; no broker/device evidence |
| SIGNAL | BLOCKED | `local_bridge.py`, `BubblePresentation.kt` | WAIT only; no CALL/PUT, final rescan, timing, lifecycle/outcomes | Regression tests; blocked on verified data and qualification |
| REPLAY | PARTIAL | `candle_intelligence.py`, `dual_market_research.py`, `frontend/candle-replay.js` | Bounded offline research, not outcome backtesting/walk-forward | Python and Node synthetic tests; no valid performance claim |
| SECURITY | PARTIAL | `local_bridge.py`, Android capture service | Local HTTPS/session, opt-in screen capture, no image storage/upload; Android/window-switch races remain | Controlled HTTPS tests; no security audit or device verification |
| BUILD | PARTIAL | Android workflow and checkpoint | Local sandbox lacks Java/SDK/adb; Android CI built and ran tests/lint for `9b31c414ae916273a057cacd53fce6138771c7cf` | See checkpoint for artifact; no device test |

Historical entries below describe earlier policy/CI snapshots and are not current OTC research rules.

- **Done:** unverified local historical CSV replay, bounded cycle accounting, Decimal OHLC microstructure, selected unconfirmed candle patterns, prior-only sequence statistics, delayed swing confirmation and simple price-action context. Authenticated local dashboard import is isolated from current bridge/overlay and cannot produce live directions. Explicit OTC import rejection; live OTC bubble says blocked and remains WAIT.
- **Done:** 61 local Python tests (0 failed/skipped), three controlled Node suites, backend CI and Android CI (9 Android tests, 0 failed/skipped). Third-party historical sample processed as unverified, with no live or broker claim. APK/CI details are in the implementation checkpoint; no physical-device validation.
- **Partial:** cycle accounting covers only the supplied interval; large gaps are rejected, not silently filled; no trading-calendar awareness or persistent cycle store. Gate records for analyzed rows cover only a limited subset, not a full production qualification system. The dashboard provides replay; it is not a full scanner/settings/backtest/performance application.
- **Not implemented:** pattern completeness, confirmation lifecycle and all requested patterns; full swing market-structure/zone system; multi-timeframe, pattern similarity, quality score, adaptive monitoring, verified live data and market detection, candle-only signal decisions/lifecycle/outcome/backtest/forward tracking, signal history or notification, import persistence/export/restore, complete Android screens, physical-device testing.
- **Blockers:** no authorized verified Quotex-compatible free live feed, no verified package/view ID or device, and sandbox lacks Android build toolchain. CI evidence and any remaining download limitation are recorded in the checkpoint; no mock data substitutes for these requirements.
- **Next:** independently verify source permissions, identity and actual prices on a consented device; add calendar-aware persistent cycles and a prior-only candle-specific backtest with outcome accounting; build atomic generation-bound qualification/publish only after validation; complete UX and device testing.
