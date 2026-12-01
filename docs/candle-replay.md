# Candle-only historical replay

The local dashboard contains a historical CSV file input. Run the private bridge per [phone setup](phone-only-setup.md); in its authenticated dashboard select a CSV, explicitly enter the claimed pair and timeframe, and run the replay. No API key is needed. The file is processed in memory and is not stored; leaving the dashboard clears the rendered output. The response is labelled `UNVERIFIED_IMPORT` and BLOCK; it has no effect on the current live WAIT-only bridge or bubble. This is not a live scanner, signal, broker-price verification or trading advice. OTC input is permanently rejected. A NORMAL label is only a claim, not proof of eligibility.

Each analyzed cycle includes a separate 23-item `critical_gate_inventory` with PASS/FAIL/UNKNOWN/NOT_APPLICABLE vocabulary. Only imported OHLC integrity and continuity between submitted rows are evaluated there; the remaining live-dependent and contextual checks are UNKNOWN. This inventory is not a live gate engine, does not verify continuity outside the supplied interval, and cannot enable signals. The existing abbreviated `gates` field remains for compatibility.

Replay includes prior-window body/range percentiles and changes, wick proportions and descriptive abnormal range/wick flags. Abnormality requires at least ten prior ranges and a nonzero median; otherwise it is unknown, not normal. Added harami, kicker, doji-star, three-inside/outside and three-methods shape labels use the exact rules in the analyzer; they are unconfirmed geometric descriptions, not standardized or predictive classifications. Gap-based shapes may be uncommon in continuous markets. Other requested pattern families, contextual validation and all 23 gates are not complete.

CSV must use timezone-aware `datetime,open,high,low,close`, oldest first, timestamps aligned to the requested timeframe. Optional `asset`, `market_type`, `timeframe_seconds` columns are checked if present. The tool accepts at most 500 records and 100 KB; at most 2,000 cycles including missing intervals. Each submitted record is analyzed, INVALID or INCOMPLETE; holes between supplied timestamps are marked MISSED or INCOMPLETE (no candles fabricated). Long gaps reject the file; trading calendar/market closures are not known. Price data is used only for research and patterns are explicitly unconfirmed shapes.

Offline CLI (Python 3.11+, no dependencies):

```sh
python3 backend/candle_replay.py /private/candles.csv --asset EUR/USD \
  --market-type NORMAL --period-seconds 60 --as-of '2026-09-26T00:00:00Z' > /private/replay.json
```

The cutoff here illustrates syntax only; use the actual historical cutoff. Both CLI and UI output gate UNKNOWN/BLOCK, even if data is valid. No arbitrary user claim can promote a feed to live or broker-compatible. CLI reports each cycle; UI shows all bounded cycles as text. The prior indicator-based backtests remain available separately and are not used by this engine.

## Actual non-broker sample processed

On 2026-12-01, the first 500 rows of [GetData EURUSD 1m sample](https://github.com/getdata-finance/eurusd-1m-ohlcv-forex-historical-data/tree/ce8660a4af27161b4669b411a36029d68b2a4cd0) were processed as external historical FX, **not Quotex data**. Subset SHA-256 `8de3f0650f5afb0ff337e6eb03ce5f03661b0aa4195f905b3767d52c8f1ae207`, 2026-03-26 02:28–10:47 UTC; cutoff 2026-09-26 00:00 UTC. Result: 500 submitted, 500 analyzed, 0 missed, 0 incomplete, 0 invalid; final BLOCK. These are cycle accounting counts, not signals, outcomes, accuracy, performance or proof that the source is correct. Dataset provenance is not independently verified. No user dataset is committed.
