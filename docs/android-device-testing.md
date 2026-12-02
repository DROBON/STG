# Android phone test procedure — not yet performed

The original checklist below describes the external private HTTPS setup. A newly reconstructed same-phone, WAIT-only Termux bridge and Android certificate-pin configuration are documented in [phone-only setup](phone-only-setup.md); that path and its new APK have not yet been validated on a real device. The older `0.1.0` APK does not include it.

**Safety:** This is an experimental research app. Do not place trades based on it. The Android overlay intentionally displays only WAIT; it cannot validate a broker price or show a qualified signal. The exact Quotex package, selected-header view ID and UI meaning are not yet known. A screen inspector may expose unrelated sensitive content; use a dedicated test device and do not save/share full UI dumps, account details or screenshots.

## Get a debug APK

The latest CI-verified Android debug build is package `com.stg.marketsync`, version `0.11.0` (code 11), Android 8.0/API 26 minimum, built at `b50d2f1efed7d0a2b1e0eb805bf44d9857ece746` in [Android CI run 46840636915](https://github.com/DROBON/STG/actions/runs/46840636915). The later bridge-only change is not packaged. It is a **debug** build, not a release or production-signed app; installation and functionality on a device are not verified. The historical `0.1.0` build described below is older and is not suitable for the current same-phone bridge.

1. After this work is committed and pushed, a push touching `android/**` or the workflow can trigger **Android debug build**. The repository must allow GitHub Actions, and the user/account needs appropriate Actions permissions. Open the repository → **Actions** → **Android debug build** → choose the relevant run and verify the commit and success. GitHub may disable Actions or require enabling it in repository settings.
2. For manual **Run workflow**, GitHub requires the workflow file to exist on the **default branch** before it appears for dispatch. Once it exists there, select the desired branch in the workflow run dropdown. If only the feature branch has it, use the push-triggered run or first arrange a reviewed merge into the default branch; this session does not perform a merge. CLI after registration: `gh workflow run android-build.yml --ref <branch>`; inspect with `gh run list --workflow android-build.yml --branch <branch>` and `gh run view <run-id> --log`.
3. Only after a successful run, download artifact **stg-android-debug-apk** from that run's Artifacts section. It contains `STG-Analyzer-debug.apk`, `SHA256SUMS`, `build-info.txt`, `badging.txt`, `permissions.txt` and `signature.txt`. These record the actual build date, source commit, version, size, package, permissions and signing verification. Check `sha256sum -c SHA256SUMS` inside the extracted artifact; verify the source commit and package before installation. The separate **android-unit-test-reports** artifact is uploaded when reports exist, including after failures. Signature validation is not proof of device installability or publisher identity. On 2026-12-01, the first push-triggered CI run failed at **Set up Android SDK**, before APK build or unit tests; it produced no artifacts. The detailed log could not be retrieved from the restricted sandbox, so the underlying error is unknown. The updated workflow checks the GitHub-hosted runner's installed SDK and installs missing required components only. The successful later run built and uploaded the APK, downloaded the artifact on the runner and verified its SHA-256 and byte match. The sandbox could not independently download the artifact due to restricted storage-network access; GitHub users should download it from the run. Inspect run logs on GitHub when needed.
For the CI runner-verified APK above, SHA-256 is `07795514b936478850ac720138222493c5707022009b009573794658ae3adc6a`, size 46,488,396 bytes, built 2026-12-02 08:24:02 UTC. [Debug artifact 15584387503](https://github.com/DROBON/STG/actions/runs/46840636915/artifacts/15584387503) expires 2026-12-16 08:24:02 UTC. Artifacts expire after 14 days; after expiry, use a newer successful run and verify its own metadata.

4. Alternative local build: install JDK 17 and Android SDK Platform 35/build-tools 35.0.0 with access to Google Maven and Gradle distributions. From repo root: `cd android && ./gradlew :app:assembleDebug :app:testDebugUnitTest`. If successful, the APK is `android/app/build/outputs/apk/debug/app-debug.apk`. Gradle 8.9 is downloaded and checksum-verified by the committed wrapper. Tests use synthetic fixtures only.
5. Install on a dedicated Android test device using `adb install -r STG-Analyzer-debug.apk` (use the path to the downloaded/extracted file), or transfer it privately and open it in Android's file manager. Android may warn that installs from unknown sources are blocked: only allow the chosen file manager/browser to install unknown apps if you trust the artifact and understand the risk, then revoke that permission afterward. A previously installed build signed with a different debug key may require uninstalling the old app first, which deletes its app data. No actual installation is verified.

## Backend and target prerequisites

The Android CI commit includes the Android module and workflow; the separately developed backend and UI may still be local and uncommitted. Do not assume they are present on the published branch. The steps below require those components to be available separately.

6. Start backend and UI using `README.md`; confirm `http://127.0.0.1:5173` works locally. The backend is intentionally bound to loopback. A phone needs a separately configured **private, authenticated HTTPS route** and a certificate Android trusts; this project does not provide one. USB `adb reverse` alone does not add HTTPS or certificate trust. Do not expose the backend or Vite publicly. Ensure clocks are synchronized because observations expire within seconds.
7. Independently verify the installed Quotex app's authenticity and identify the resource ID of **the currently selected market header**, not a tab list, balance or account element. Accessibility may expose no suitable ID, the selected element may not include an explicit NORMAL/OTC marker, or it may be a WebView. In those cases stop: detection must remain UNKNOWN. No verified package/ID is supplied here.
8. On your private backend machine, copy the contents of `data/.local_api_token` into the phone app by a private channel; do not disclose or log it. It grants full API access.

## What Android permissions mean

- **Internet**: connects to the configured private HTTPS backend; Android grants this normal permission at install time.
- **Accessibility**: required to read the user-selected header view; it is broad screen access and a wrong ID may expose unrelated text locally. It does not take screenshots.
- **Display over other apps**: optional for the floating bubble; overlays can cover sensitive controls. Without it the app attempts a status-notification fallback.
- **Notifications**: on Android 13+ optional runtime permission for visible status notifications; denying it can limit fallback visibility. These are status notifications, not validated signals.
- **Foreground service / special use**: declared for user-controlled ongoing monitoring and its status indicator; not a separate data source or signal permission.

## Permission and market switching checklist

5. Open Market Sync, review the disclosure, enter the verified package, selected-header ID, private `https://` base URL and token; save. Enable **Market Sync detector** in Android Accessibility Settings: this broad system permission is needed to read the configured header, and can expose screen contents to the service. Enable overlay permission only if you want a bubble over other apps; it can obscure controls. On Android 13+, allow notification permission if you want the ongoing status notification; if denied, visibility of the fallback may be limited. The service reads the configured element locally only while monitoring. An incorrect ID may expose unrelated text locally; do not configure one until verified.
6. Start monitoring from the app. Confirm a foreground notification appears. If overlay permission is denied, confirm notification-only fallback; whether notifications appear also depends on system notification permission. Monitoring cannot start if accessibility service is not enabled.
7. Open Quotex and select EUR/USD. If the exact configured element is visible and reads e.g. `EUR/USD NORMAL`, the overlay may show `EUR/USD · NORMAL · UNVERIFIED · WAIT`. If not, it must show MARKET UNKNOWN. Check backend scanner status separately; the configured detection event contains no price and should produce WAIT, never a CALL/PUT.
8. Change to GBP/USD. Verify the overlay clears or changes immediately to UNKNOWN/WAIT on selection and never retains an old actionable signal. Check backend detection becomes GBP/USD only if the selected header exposes an explicit type; if the bridge is disconnected, backend expiry can take up to 30 seconds plus scheduling/network delays. This is not an instantaneous network guarantee.
9. Repeat USD/JPY. Where an explicit OTC label is actually visible, select EUR/USD OTC: the old context should be invalidated and backend must show `OTC SIGNALS DISABLED — MARKET UNVERIFIED`. With no explicit marker, expect UNKNOWN, not inferred NORMAL. Never substitute a normal FX feed for OTC.
10. With optional on-device OCR consent and a narrow numeric-label crop, test unsupported, missing, multiple, clipped or obscured text and expect UNKNOWN/WAIT. The parser tests are synthetic; the actual recognizer, MediaProjection behavior and accuracy still require a consented device test. Review SDK metrics disclosure before enabling OCR.
11. Test disconnecting the private HTTPS link. The overlay/notification should report OFFLINE and remain WAIT; stale local identity should clear after 15 seconds. Test network recovery and inspect backend state once reconnected. This does not verify price matching or provider freshness.
12. Where a real live provider is independently available, disconnect it or wait until data is stale: backend must say DATA OFFLINE/STALE and no signal. No verified broker reference price is available through the Android bridge, so this is not an end-to-end price-matching test. The controlled Python tests cover mismatch/staleness but are not device results.
13. Move and tap the bubble to expand/collapse; ensure it does not obscure critical controls. Long-press it or stop from the app. Verify local state clears and foreground notification stops. Permission-denied and OS lifecycle behavior require real-device validation and may differ by Android vendor/version.
14. Background Quotex, return to it, lock/unlock the screen and force-stop the app. Ensure UNKNOWN/WAIT while backgrounded or locked, and explicitly restart monitoring after service/process restart. Test permission revocation and screen rotation. Report failures without collecting private information.
15. Stop monitoring. Confirm no screenshots or OCR text are saved or sent. With capture and optional diagnostic consent, bounded screen metadata and separately opted-in estimated OHLC may also be sent to the pinned same-phone bridge; test this with non-sensitive content. The numeric OCR and MediaProjection paths are experimental and require explicit separate consent. The app has no broker credentials or trading operations. Use **Forget settings and encrypted token** to remove local configuration; stop backend too if immediate remote invalidation is essential, since an offline final event may never arrive.

Record pass/fail for each item with Android version, app version, timing, permissions and privacy-safe observations. Do not mark a step passed until observed on a real device.

## Privacy-safe test-result template (not performed)

- Date / Android version / phone model / app build commit:
- Source run / APK SHA-256 / installation result:
- Accessibility / overlay / notification permissions (granted or denied):
- Verified Quotex authenticity / selected-header ID (do not include private UI dumps):
- Initial state, backend connectivity and WAIT / notification status:
- EUR/USD and explicit NORMAL or OTC marker — observed vs UNKNOWN:
- GBP/USD switch / previous identity invalidated / elapsed time:
- Data source / freshness / price compatibility (verified, estimated, unknown, unavailable or stale):
- Network offline / stale / recovery / app background and return:
- OTC behavior / missing or ambiguous labels / overlay denied / monitoring stopped:
- Privacy checks, failure details and next action (never include secrets or screenshots):

The native app is a configuration screen, not a full dashboard; scanner status must be inspected through the separately available backend UI. No live feed, price, signal or notification correctness is established by this template.
