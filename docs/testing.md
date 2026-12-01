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

The tests exercise localhost HTTPS, authentication, controlled detection switches, stale states, context races, SQLite and synthetic historical calculations. They do not validate live provider behavior, broker prices, Quotex UI, Android permissions, overlays, battery life or actual signals. Synthetic test input is never a live feed. Android CI/local build requires JDK 17, SDK 35, Gradle dependencies and the documented workflow; see [Android build](android-build-ci.md). No physical device or emulator is available in this workspace; use the checklist before claiming device support.
