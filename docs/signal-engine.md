# Signal and indicators

The live application has **no qualified CALL/PUT engine**. Backend, dashboard and bubble always show WAIT; no scores, expiry suggestions, signals, automatic orders or signal notifications are implemented. Unverified identity, missing feed, stale data and OTC remain blocked. There is no validated broker reference.

For offline research only, `backend/indicators.py` calculates EMA 9/21, Wilder RSI 14, MACD 12/26/9, simple mean true range 14, preceding 20-bar high/low and candle body/range after validating contiguous closed bars. The previous high/low exclude the evaluated candle. `historical_backtest.py --features` uses only the last contiguous segment. Features do not determine a live signal, verify compatibility or estimate win probability. Pullback, range/regime classification, multi-timeframe confirmation, signal scoring, atomic publication and live integration remain unimplemented.
