# Offline experiment and data boundaries

This is **not a Quotex backtest**, trade recommendation, payout estimate or live feed. This module is isolated from the phone bridge, dashboard and Android overlay. They remain WAIT-only. The optional Twelve Data adapter (`backend/market_data.py`) supports only explicitly requested normal FX, validates returned symbol, interval, UTC timestamps, OHLC and freshness, excludes unclosed bars, and marks `broker_compatible: false`. It is not connected to the app, has only synthetic parser tests, and has not been tested against the provider: outbound access to the provider failed and no API key was available. It does not fetch OTC. Its timestamp/metadata assumptions must be confirmed against actual provider documentation and responses before any use. It never logs keys; never put them in frontend code. Access and licensing/terms must be checked independently.

## Reproduce the separate historical experiment

Python 3.11+; no external Python packages. Download the GetData repository sample from [GitHub at the recorded commit](https://github.com/getdata-finance/eurusd-1m-ohlcv-forex-historical-data/tree/ce8660a4af27161b4669b411a36029d68b2a4cd0) using GitHub or its archive, then run:

```sh
python3 backend/historical_backtest.py /path/to/EURUSD_1m.csv --period-seconds 60 --split 0.7
python3 -m unittest discover -s backend/tests -v
```

Input CSV must contain `datetime,open,high,low,close`; timestamps must have timezone, increase strictly by multiples of period, and prices must be finite, positive, and inside consistent OHLC bounds. Gaps are counted, never filled, and reset EMA/warm-up. This does not establish the data's integrity or broker provenance. UTC boundary alignment is not required by the offline CSV parser; check data conventions before comparing datasets. No file is shipped.

## Method

A fixed EMA 9/21 baseline is calculated on closes, seeded from the first close of each contiguous segment. After 50 contiguous bars, the sign of EMA9−EMA21 is the hypothetical direction at a close. A hypothetical entry at the **immediately following** candle's open and exit at its close are evaluated; the next candle must be contiguous. Equal EMAs cause no evaluation. A tie means equal entry and exit and is excluded from directional accuracy. The output includes ties and all counts. The first 70% of rows define the in-sample period; the rest is an untouched chronological out-of-sample period, assigned by entry bar. Previous bars may warm the test period, but no future bar is used for indicators. No parameter fitting was performed. The next open may be impossible to obtain after processing the close; payout, spread, slippage, latency, fees and fill uncertainty are omitted, so directional accuracy is **not profitability**. Price agreement with Quotex, OTC behavior, market sessions and real execution are unverified. This single baseline and split are not sufficient to establish generalizable performance.

## Actual run in this workspace, 2026-12-01

Source: GetData sample above, provided as external historical EUR/USD spot data, not broker-specific. SHA-256 `45809545ca938322235142925d69f7c39ad4cb18d7836b9ffa090ee2653bc8f0`; 189,634 rows, 2026-03-26 02:28 UTC to 2026-09-25 20:59 UTC; 86 gap boundaries. Out-of-sample begins 2026-08-03 06:52 UTC. Counts below reflect this precise snapshot and assumptions, not real trades:

| Segment | Evaluated | Correct up / down | Incorrect | Ties | Directional accuracy excluding ties |
|---|---:|---:|---:|---:|---:|
| In-sample | 131,743 | 28,884 / 30,290 | 60,790 | 11,779 | 49.33% |
| Out-of-sample | 55,108 | 12,025 / 12,362 | 25,204 | 5,517 | 49.18% |

No win rate, profit, confidence score or Quotex compatibility is inferred. Synthetic test fixtures exercise validation and chronology only and are never reported as market data.

## Remaining integration gates

- Verify the official app/package and accessible header ID on a consented device. Current configurable single-field Accessibility observation remains unverified; no screenshot/OCR service is enabled.
- Establish a legitimately authorized, stable broker-compatible quote/candle source separately for normal and OTC with exact identity, timeframe, freshness and independent price matching. Third-party spot data cannot establish this.
- Design and test a generation-bound analysis pipeline, persisted history, risk/payout-aware evaluation, scan scheduling, and notifications. The current UI and bubble deliberately cannot display directional signals.
- Test switching, stale/offline, accessibility privacy, certificates and background behavior on real supported devices; audit security before any non-loopback or production use.
