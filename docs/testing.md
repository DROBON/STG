# Testing

From repository root:

```sh
python3 -m unittest discover -s backend/tests -v
node --check frontend/dashboard.js && node --check frontend/history.js
node frontend/test-dashboard.js && node frontend/test-history.js
python3 -m py_compile backend/*.py
sh -n backend/setup_phone.sh
git diff --check
```

At source commit `5be82db208cc54327eb5c4463e713ceed22aa303`, 49 Python tests passed locally (0 failures, 0 skips), both controlled Node test scripts passed, and [phone bridge CI](https://github.com/DROBON/STG/actions/runs/46723330783) passed. [Android CI](https://github.com/DROBON/STG/actions/runs/46723330866) passed 9 tests with 0 failures and 0 skips. No separate frontend build is needed for the dependency-free static assets; no standalone type checker or linter was run. The tests exercise localhost HTTPS, authentication, controlled detection switches, stale states, context races, SQLite and synthetic historical calculations. They do not validate live provider behavior, broker prices, Quotex UI, Android permissions, overlays, battery life or actual signals. Synthetic test input is never a live feed. Android CI/local build requires JDK 17, SDK 35, Gradle dependencies and the documented workflow; see [Android build](android-build-ci.md). No physical device or emulator is available in this workspace; use the checklist before claiming device support.
