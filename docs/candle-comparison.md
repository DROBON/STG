# Offline candle comparison (research only)

`backend/compare_candles.py` compares two independently supplied local historical files, potentially a legally obtained broker reference and candidate-provider export. **No such verified Quotex data is currently available to this project.** The tool makes no network requests, places no orders and does not connect to or enable the application's signal path. Output is always `NOT_VERIFIED` even if all numbers match: files and user labels cannot establish provenance, permission, live latency, equivalence in other conditions, or signal profitability. The comparison is not a broker certification or a recommendation to trade.

## Input and privacy

Use only data you are authorized to access and retain. Do not send credentials, account information, session identifiers, screenshots or full screen dumps. Keep records locally; results include SHA-256 hashes and aggregate price differences but no file paths or raw prices. CSV values must be genuine supplied observations, not generated, interpolated, or assumed to be Quotex-compatible. Do not put private datasets in the repository.

Each UTF-8 CSV must contain the header:

```text
datetime,asset,market_type,timeframe_seconds,open,high,low,close
```

- Each row must declare the exact same requested uppercase pair, explicit `NORMAL` or `OTC`, and matching timeframe. These are **claims in the file**, not authenticated identity. Never compare normal and OTC as though they were the same market.
- Use timezone-aware ISO 8601 candle **start** timestamps. The tool requires UTC-period alignment, strictly increasing distinct timestamps in period multiples, and positive, finite, consistent OHLC values. Unsupported price precision/range, duplicate columns, unclosed bars, bad identity, malformed rows and files above 64 MiB are rejected. Each file needs at least two bars. No rows are filled or silently sorted.
- A required `--as-of` timestamp with timezone is the user's declared cutoff; bars closing after it are rejected. The program does not verify that the cutoff represents the actual collection time or that bars truly came from a live feed.
- Do not compare charts whose timeframes, start-time conventions, pair, market type, price type, or timezone differ. A market can have legitimate calendar gaps. Investigate gaps rather than invent missing values.

## Run

Python 3.11+, standard library only:

```sh
python3 backend/compare_candles.py /private/reference.csv /private/candidate.csv \
  --asset EUR/USD --market-type NORMAL --period-seconds 60 \
  --as-of '2026-12-01T12:00:00Z'
```

The cutoff shown is an example of the required format, **not evidence of an actual data collection**. Replace all inputs with your own genuine records. Use `OTC` only when both independent sources explicitly identify that exact OTC market. An error means no comparison was made.

The report lists each input's hash, observed time range and gap boundaries, common timestamps, per-file unmatched counts (both total and within the overlapping span), and exact-match count plus mean, 95th percentile and maximum absolute OHLC differences. Percentile uses nearest rank. Unmatched counts within overlap do not measure timestamps missing in both sources; gap boundaries help expose missing intervals, but do not fully characterize calendars. It uses decimal arithmetic; it does not pick a pass/fail threshold. Matching closed candles cannot establish real-time behavior, execution-price equivalence, data integrity, source rights, or OTC compatibility. Live qualification still needs independent observations across conditions, security and device review as described in [live readiness](live-readiness.md).

Run controlled logic tests with `python3 -m unittest discover -s backend/tests -v`. Test CSVs are synthetic and are never treated as live or as proof of compatibility.
