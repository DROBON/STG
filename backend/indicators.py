"""Pure descriptive features for supplied historical candles; never issues signals."""
import math


def ema(values, span):
    if span < 1 or not values:
        raise ValueError('EMA needs values and positive span')
    result = [values[0]]
    alpha = 2 / (span + 1)
    for value in values[1:]:
        result.append(result[-1] + alpha * (value - result[-1]))
    return result


def rsi(closes, period=14):
    if period < 1 or len(closes) < period + 1:
        raise ValueError('insufficient RSI history')
    changes = [b - a for a, b in zip(closes, closes[1:])]
    gain = sum(max(x, 0) for x in changes[:period]) / period
    loss = sum(max(-x, 0) for x in changes[:period]) / period
    for change in changes[period:]:
        gain = (gain * (period - 1) + max(change, 0)) / period
        loss = (loss * (period - 1) + max(-change, 0)) / period
    if loss == 0:
        return 100.0 if gain > 0 else 50.0
    return 100 - 100 / (1 + gain / loss)


def features(candles, period_seconds, as_of):
    """Candles=(UTC datetime,open,high,low,close), oldest first.

    Only contiguous closed candles are accepted. Output is descriptive, not a
    signal, probability, provider verification or evidence of profitability.
    """
    if period_seconds <= 0 or len(candles) < 50 or as_of.tzinfo is None:
        raise ValueError('insufficient data, invalid period or cutoff')
    for i, (stamp, op, hi, lo, close) in enumerate(candles):
        if stamp.tzinfo is None or not all(math.isfinite(x) and x > 0 for x in (op, hi, lo, close)):
            raise ValueError('invalid candle')
        if hi < max(op, lo, close) or lo > min(op, hi, close):
            raise ValueError('invalid OHLC')
        if stamp.timestamp() + period_seconds > as_of.timestamp():
            raise ValueError('unclosed candle')
        if i and (stamp - candles[i-1][0]).total_seconds() != period_seconds:
            raise ValueError('gaps or duplicate timestamps')
    closes = [c[4] for c in candles]
    fast, slow = ema(closes, 9)[-1], ema(closes, 21)[-1]
    line = [a-b for a, b in zip(ema(closes, 12), ema(closes, 26))]
    signal = ema(line, 9)[-1]
    true_ranges = [max(c[2] - c[3], abs(c[2] - prev[4]), abs(c[3] - prev[4]))
                   for prev, c in zip(candles, candles[1:])]
    atr = sum(true_ranges[-14:]) / 14  # Simple mean true range, not Wilder ATR.
    prior = candles[-21:-1]  # Do not include the evaluated bar in prior levels.
    support, resistance = min(c[3] for c in prior), max(c[2] for c in prior)
    latest = candles[-1]
    return {'status': 'HISTORICAL_UNVERIFIED', 'signal': 'WAIT',
            'last_closed_utc': latest[0].isoformat(), 'bars': len(candles),
            'ema_9': fast, 'ema_21': slow, 'rsi_14_wilder': rsi(closes),
            'macd_12_26': line[-1], 'macd_signal_9': signal,
            'macd_histogram': line[-1] - signal, 'mean_true_range_14': atr,
            'prior_20_low': support, 'prior_20_high': resistance,
            'close_above_prior_high': latest[4] > resistance,
            'close_below_prior_low': latest[4] < support,
            'last_candle_body': abs(latest[4] - latest[1]),
            'last_candle_range': latest[2] - latest[3]}
