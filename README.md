# STG — experimental Android market indicator

This repository contains an experimental Android accessibility and opt-in screen-observation companion, a phone-local **WAIT-only** bridge and a local web dashboard. It is not ready for trading. QxBroker compatibility, broker prices, live data, account context and Android behavior have not been verified on a device; no CALL/PUT, verified OCR, signal notifications or trading is implemented. Experimental opt-in OCR uses bundled ML Kit on-device; its SDK may send metrics to Google, as disclosed in the app. The personal dashboard/CLI accepts only explicit Demo or Real **claims** and NORMAL-claimed historical imports; OTC is rejected and all research remains BLOCK. Legacy isolated OTC research code remains for compatibility and regression tests, not exposed through the personal dashboard/CLI; it is not a real-Forex engine. The local manual risk/news preview never verifies account data or news coverage. See [candle replay](docs/candle-replay.md) and [screen observation](docs/screen-observation.md).

The earlier backend/frontend were not committed and are absent. The new bridge and dashboard are minimal replacements, not the former analysis engine. Do not expose them to the network or share the token.

- [Phone-only Termux setup and limitations](docs/phone-only-setup.md)
- [Android build and earlier CI checkpoint](docs/android-build-ci.md)
- [Device-testing checklist](docs/android-device-testing.md)
- [Third-party repository research](docs/repository-research.md)
- [Offline research backtest and feed limitations](docs/offline-research.md)
- [Real-data readiness and blockers](docs/live-readiness.md)
- [Offline candle comparison](docs/candle-comparison.md)
- [Candle-only research replay](docs/candle-replay.md) · [Implementation limits](docs/advanced-candle-engine-plan.md)
- [Architecture](docs/architecture.md) · [Data sources](docs/live-data-sources.md) · [Detection](docs/market-detection.md)
- [Signal limitations](docs/signal-engine.md) · [Backtesting](docs/backtesting.md) · [Privacy](docs/security-and-privacy.md)
- [Testing](docs/testing.md) · [Limitations](docs/limitations.md) · [Checkpoint](docs/checkpoint.md)

The standalone offline backtest operates on a separately supplied historical CSV; the experimental external-FX adapter is not connected to the app or verified against its provider. Neither can establish broker-price compatibility or produce live signals.

Run bridge tests: `python3 -m unittest discover -s backend/tests -v`. Check the dependency-free dashboard using `node frontend/test-dashboard.js && node frontend/test-history.js && node frontend/test-candle-replay.js && node frontend/test-risk-preview.js` (no build step). Build Android using `cd android && ./gradlew :app:assembleDebug :app:testDebugUnitTest` with JDK 17 and Android SDK 35, or use the Android GitHub Actions workflow. Only use an APK from a successful run and verify its checksum. A real-device test is still required.
