# Android + Termux phone-only experiment

**Status:** This is a newly reconstructed, deliberately limited local bridge and dashboard, not the missing earlier backend, frontend or signal engine. It has only synthetic/localhost tests; it has not been run on a real Android phone or Quotex. It never obtains market prices or live candles, never generates CALL/PUT, and never trades. It reports WAIT; OTC signals remain disabled. It does not identify the official Quotex package or selected-header ID.

## Requirements

- Android 8.0+ and the new Android APK that includes the **same-phone certificate SHA-256** field. The older `0.1.0` APK cannot use this feature. Version `0.2.0` was built in [CI run 46709061012](https://github.com/DROBON/STG/actions/runs/46709061012), commit `e66f18ec5963a45c1358cb952a7bb0b193690e77`; the runner built and downloaded/verified its artifact. Its APK SHA-256 is `0adb7946b7fa1186962d2c654c11cd7d4b479aab96135b788e0881692911ab3d`, size 852287 bytes. Artifact retention ends 2026-12-15. Different debug builds may be signed by different keys and may require uninstalling the previous app, deleting its app data. No Android device test has occurred.
- A newer verified debug build of the same Android source is documented in [Android CI](android-build-ci.md); use that run's own APK checksum. The APK is only the companion and does not include the Termux bridge or dashboard.
- Termux with access to its package repositories; Python and OpenSSL are required. This is intended for one phone only, with no public server. Android background restrictions may stop Termux.
- Independently verified target app/package and the exact selected-market view ID. No verified Quotex package or ID is supplied. If the header has no accessible ID or explicit `NORMAL`/`OTC` marker, detection remains UNKNOWN; do not infer type. Accessibility access is broad, so do not use an unverified ID or collect unrelated UI content.

## Setup in Termux

Cloning the GitHub branch includes only changes actually pushed to it; check the commit and CI status. Previously supplied `STG-phone-local.zip` may be older than the current source and does not contain the optional history feature. To use a current archive if supplied, download it on the phone, run `termux-setup-storage`, install `python openssl unzip`, extract it into a new empty directory, and `cd` into the extracted `STG-phone` folder. For a published reviewed branch, the following clone commands apply. The repository is public as of this checkpoint. Commands do not use or require a GitHub password/token.

```sh
pkg update
pkg install -y git python openssl
git clone --branch arena/aeab445c-stg https://github.com/DROBON/STG.git "$HOME/STG-phone"
cd "$HOME/STG-phone"
sh backend/setup_phone.sh
```

If `STG-phone` already exists, do not overwrite it; use another folder or inspect it first. Setup creates `~/.stg-phone/` mode 700, a random token and TLS certificate/private key mode 600. It prints the HTTPS URL and public certificate SHA-256 pin; it does **not** print the token. Keep the key and token private. Never paste them in chat, screenshots, a public repository or browser URLs.

To view the token **locally on the phone only**, run `cat "$HOME/.stg-phone/token"`, copy it into Market Sync, then clear the terminal screen. Do not send it to anyone. Copy the certificate SHA-256 displayed by setup too; if needed, run `sh backend/setup_phone.sh` again (it keeps the existing identity). Run the backend and leave Termux running:

```sh
cd "$HOME/STG-phone"
python backend/local_bridge.py
```

Optional: stop the server and run `python backend/local_bridge.py --record-detections` to explicitly enable private local SQLite history. Recording is off by default. Only changed parsed pair/type/timestamp observations are stored, marked unverified; no screen text, price, signal or trade is stored. Up to 1,000 records are kept; records older than 30 days are hidden from reads and deleted on the next recorded change. The database is unencrypted in the private config directory. To stop recording, restart without the flag. To delete history, stop the server first and deliberately remove `~/.stg-phone/detection-history.sqlite3` and its SQLite journal if one exists. Do not remove the token or TLS key. Backup/restore is not implemented.

### Offline history backup and restore

Stop the bridge first to obtain a coordinated set of snapshots. For each existing database, use a separate new filename in a directory owned by you with mode `0700`, for example:

```sh
mkdir -p "$HOME/.stg-backups" && chmod 700 "$HOME/.stg-backups"
python -m backend.history_backup backup --kind research --source "$HOME/.stg-phone/research-outcomes.sqlite3" --destination "$HOME/.stg-backups/research-snapshot.sqlite3"
python -m backend.history_backup restore --kind research --source "$HOME/.stg-backups/research-snapshot.sqlite3" --destination "$HOME/.stg-phone/research-restored.sqlite3"
```

Use `--kind detections` for `detection-history.sqlite3`, `--kind wait` for `wait-decisions.sqlite3`, or `--kind early` for `early-research.sqlite3`. The commands copy a consistent SQLite snapshot including WAL, check integrity and recognized schema, and **refuse to overwrite any existing destination**. Test a restore into a new name while stopped; do not replace your original database without first retaining and verifying a separate copy. Stop the app before any deliberate manual switch to a restored file. There is no automatic in-place restore, merge, CSV export, encryption, multi-database atomic snapshot, or authenticated backup. A research snapshot contains all account claims together; keep it private and do not share it as a single-account export. Supported versions are detection/wait v1, research v2, and early v1/v2. A v1 early snapshot is preserved unchanged and validated via a disposable migrated copy; opening it in the application migrates it transactionally. V1 research must first be migrated by the existing application; the backup command never migrates the source. A crash can leave a private `.stg-history-*.tmp` file; after verifying no backup is running, inspect/remove that temporary file. If publication succeeds but a subsequent filesystem sync reports an error, verify the new destination before retrying. SQLite integrity is structural, not source authenticity or a full semantic audit.

For offline hypothesis persistence, start the bridge with `--record-early-research`. Its separate unencrypted private `early-research.sqlite3` stores a user-claimed account, pair, timestamps, experimental horizon, prefix hash, rule descriptors, claimed reference close and historical replay transition hashes—not the CSV or actual outcomes. Imported data may append an unverified expiry or invalidation event; gaps stay unresolved and conflicting imports are refused. The checksum/hash is not authentication. It is limited to 1,000 records/30 days from recording; records are hypothetical and do not become live alerts. To stop recording, restart without the flag; delete the database and SQLite journal only after stopping the bridge and only if you deliberately want to remove this data. Backups include all account claims and must be kept private.

Other independent opt-ins: `python backend/local_bridge.py --record-wait-decisions` stores bounded, private WAIT lifecycle transitions; `python backend/local_bridge.py --record-research-outcomes` stores hypothetical walk-forward fold counts, claimed Demo/Real account and market/timeframe and the SHA-256 of the imported UTF-8 CSV (legacy records retain UNKNOWN account). These flags may be combined. The latter does **not** store the CSV itself, screenshots, prices or broker outcomes; a hash identifies an input but does not authenticate its source. Records are unencrypted in the private config directory, limited to 1,000 rows/30 days and not a complete audit export. To stop either recording restart without its flag; after stopping the server, remove `~/.stg-phone/wait-decisions.sqlite3` or `~/.stg-phone/research-outcomes.sqlite3` and any corresponding SQLite journal only if you deliberately want to delete that history. The dashboard filter cannot create verified broker results.

The dashboard's local manual risk preview accepts user-supplied balance/risk limits, loss per unit and an optional pasted calendar CSV with header `timestamp,currency,impact,title`. Each event needs an ISO-8601 timestamp with timezone, a three-letter currency, LOW/MEDIUM/HIGH impact and a title. Example: `2026-01-01T12:30:00Z,USD,HIGH,Rate decision`. It checks relevant high-impact events in the chosen before/after window and user-entered loss, streak and cooldown limits, but never establishes complete news coverage, verified account balances, trusted risk history or trading permission. Amounts and events remain in memory for the request; do not paste sensitive content. This is not a substitute for risk advice.

The server binds **only** `127.0.0.1:8765`, serves HTTPS, requires the token for native API access and rejects browser-origin detection writes; the dashboard uses a separate restricted session. A different app on the same phone may still reach loopback; keep the token private. No public deployment, multi-user accounts, roles or security audit are provided; the local dashboard has a basic login attempt limit. The OS may stop Termux when backgrounded. Open another Termux session and run `cd "$HOME/STG-phone" && python backend/status_phone.py` to check status; it does not print the token. Stop the server using Ctrl+C. Generated certificate expires after 90 days; regenerate only after deliberately removing the old certificate/key from your private directory and update the app's pin. Do not delete the token unless you intend to rotate it and update the app too.

## Local dashboard (experimental)

The bridge now serves a same-device dashboard at `https://127.0.0.1:8765/`. It reads the current local status; it never creates data or sends market events. Log in with the local token; the session is memory-only, expires after 15 minutes and uses an HttpOnly, Secure, SameSite=Strict cookie. Sign out when finished. Detection writes remain forbidden from browser origins. Never open the service via another host or share the token.

**TLS limitation:** The bridge creates a self-signed certificate, so Android browsers may reject it or show a certificate warning. Browser support and trustworthy certificate verification on a phone have not been tested. Do not bypass a warning unless you independently verify the certificate fingerprint on the same device; if you cannot verify it, do not enter the token. The Android app uses a separately configured certificate pin; its phone behavior also needs testing. The Termux `python backend/status_phone.py` command is an alternative status check that explicitly trusts the local certificate. Do not install a broadly trusted CA just to bypass this warning.

## Configure the experimental Android app

1. Open Market Sync. Enter the *independently verified* package and exact selected-header view ID; if unknown, stop and do not guess.
2. Set backend URL to `https://127.0.0.1:8765`, enter the 64-hex certificate SHA-256 printed by setup, and enter the locally generated token. Save; never share the token. The Android bridge accepts this pin only for `127.0.0.1`; remote HTTPS continues to use Android's normal trust store. Hostname verification remains enabled.
3. Enable Market Sync accessibility only after understanding that the permission grants broad system access. It attempts to inspect one configured view while monitoring; a wrong ID may reveal unrelated text locally. Optionally enable overlay permission so the bubble can appear, and notification permission on Android 13+ for status notification. These are not signal notifications.
4. Start monitoring, open the verified target app and switch markets. Observe UNKNOWN/WAIT when identity is ambiguous and WAIT even when a pair is parsed. Use the status command above for the bridge's unverified state. No verified broker price, live feed, verified OCR or actionable signal is provided. Optional consent-based OCR and screen observation are experimental and not device-validated.
5. Test leaving the target app, offline Termux, stale events and stopping monitoring. The app does not save screenshots or place orders. Do not use it for trading. Report only privacy-safe outcomes and Android version, not tokens, balances, account details or full UI dumps.

## Limitations

The bridge accepts only unverified accessibility observations and returns WAIT. On 2026-12-01 the earlier bridge's 12 controlled Python tests passed in [CI](https://github.com/DROBON/STG/actions/runs/46709061148); Android CI ran 9 unit tests successfully. Later workspace changes have additional local Python and controlled Node tests; their CI status must be checked for the actual commit. These are not phone or Quotex results. The local dashboard reports unverified status and offers isolated offline research. The Android companion has experimental consent-based MediaProjection and separately opted-in numeric OCR, but these are not connected to broker-verified candles or live analysis. There is no broker matching, live strategy or CALL/PUT notification. It is a prototype, not a recreation of the previously reported 50-test backend. Actual Android certificate pinning, same-phone network connectivity, Quotex identity, market switching, foreground service and OS lifecycle need real-device validation. The earlier debug APK is not a build of this new feature.
