# STG — experimental Android market indicator

This repository contains an experimental Android accessibility companion and a small **WAIT-only** phone-local bridge. It is not ready for trading. Quotex identity, UI, live data and Android behavior have not been verified on a device; no broker price, CALL/PUT, OCR, signal notifications or trading is implemented. OTC signals are disabled.

The earlier backend/frontend were not committed and are absent. The new bridge is a minimal replacement, not the former analysis engine. Do not expose it to the network or share its token.

- [Phone-only Termux setup and limitations](docs/phone-only-setup.md)
- [Android build and earlier CI checkpoint](docs/android-build-ci.md)
- [Device-testing checklist](docs/android-device-testing.md)

Run bridge tests: `python3 -m unittest discover -s backend/tests -v`. Build Android using `cd android && ./gradlew :app:assembleDebug :app:testDebugUnitTest` with JDK 17 and Android SDK 35, or use the Android GitHub Actions workflow. Only use an APK from a successful run and verify its checksum. A real-device test is still required.
