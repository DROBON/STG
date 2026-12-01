# Historical backtesting (offline only)

See [offline research](offline-research.md) for actual reproducible EUR/USD external-FX data and prior results, not Quotex data. `historical_backtest.py` uses an EMA9/21 baseline, 70/30 chronological split, next-bar open-to-close, and excludes ties from directional accuracy. It resets on gaps; no fee, latency or payout is modeled. Optional `--features` reports descriptive indicators only. No live app signal depends on this tool.

`expiry_backtest.py` is a separate fixed-parameter baseline with chronological non-overlapping blocks, no fitting or optimization, past-only EMA warmup, no overlapping positions, configurable bar delay and expiry, user-specified hypothetical stake/payout/fees and adverse price-unit slippage on both entry and exit. Positions crossing a data gap or fold boundary are skipped. It reports directional wins/losses/draws, hypothetical net, mean net per signal, maximum drawdown from a zero baseline, losing streak, and a Wilson 95% interval of decided outcomes. Fold metrics reset at boundaries. Draws return stake but pay the assumed fee. Both data and financial assumptions must be real and appropriate to the intended use; this model does not fetch or verify them. The interval assumes independent outcomes and can be misleading with autocorrelated markets. Bars are assumed executable at entry open/expiry close; actual trading latency, price types, fills, payout variation and broker behavior are not verified. Net is hypothetical, never actual trade P&L or a promise of profitability.

```sh
python3 backend/expiry_backtest.py /private/history.csv --period-seconds 60 \
  --payout 0.8 --fee 0 --slippage 0 --stake 1 --expiry-bars 1 --delay-bars 1 --folds 4
```

These parameters are examples, **not** real payout/cost information. The input schema is `datetime,open,high,low,close`, chronological and timezone-aware. Dataset hash is reported after checking for accidental file changes during loading. Walk-forward parameter training, regime evaluation, strategy comparison, transaction-level execution, calibrated uncertainty and UI integration are not implemented. No real Quotex backtest has been performed.
