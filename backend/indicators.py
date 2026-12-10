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


def technical_snapshot(candles, period_seconds, as_of):
    """Causal descriptive indicators on contiguous, closed, unverified bars.

    Input tuple: (aware UTC-compatible datetime, open, high, low, close), oldest
    first; cutoff is explicit. EMA starts from the first close and is exposed only
    after its span. MACD is 12/26 first-close EMA, signal seeded from the 26th
    MACD observation, exposed after 34 closes. ATR and ADX use Wilder smoothing
    on transitions (need 15/28 bars respectively). Bollinger uses population
    standard deviation on 20 closes. Flat movement yields ADX 0, not infinity.
    Values are descriptions, never signals or calibrated probabilities.
    """
    import datetime as dt
    import statistics
    if (type(period_seconds) is not int or not 1 <= period_seconds <= 86400 or
            not isinstance(candles, (list, tuple)) or not 1 <= len(candles) <= 500 or
            not isinstance(as_of, dt.datetime) or as_of.tzinfo is None or as_of.utcoffset() is None):
        raise ValueError('invalid indicator input')
    clean = []
    for bar in candles:
        if not isinstance(bar, (list, tuple)) or len(bar) != 5:
            raise ValueError('invalid candle')
        stamp, *values = bar
        if (not isinstance(stamp, dt.datetime) or stamp.tzinfo is None or stamp.utcoffset() is None or
                any(type(v) not in (int, float) or not math.isfinite(v) or not 1e-12 <= v <= 1e13 for v in values)):
            raise ValueError('invalid candle')
        op, hi, lo, close = values
        if hi < max(op, lo, close) or lo > min(op, hi, close):
            raise ValueError('invalid OHLC')
        seconds = stamp.timestamp()
        if seconds % period_seconds or seconds + period_seconds > as_of.timestamp():
            raise ValueError('unaligned or unclosed candle')
        if clean and seconds - clean[-1][0].timestamp() != period_seconds:
            raise ValueError('non-contiguous candles')
        clean.append((stamp, op, hi, lo, close))
    closes = [b[4] for b in clean]
    count = len(clean)
    out = {'status':'HISTORICAL_UNVERIFIED', 'signal':'BLOCK', 'bars':count,
           'ema_9':None, 'ema_20':None, 'ema_50':None, 'ema_200':None, 'rsi_14':None,
           'macd':None, 'atr_14_wilder':None, 'adx_14_wilder':None, 'bollinger_20':None,
           'calibration_status':'NOT_CALIBRATED'}
    for n in (9, 20, 50, 200):
        if count >= n:
            out[f'ema_{n}'] = ema(closes, n)[-1]
    if count >= 15:
        out['rsi_14'] = rsi(closes, 14)
    if count >= 34:
        line = [a-b for a, b in zip(ema(closes, 12), ema(closes, 26))][25:]
        sig = ema(line, 9)[-1]
        out['macd'] = {'line':line[-1], 'signal':sig, 'histogram':line[-1]-sig}
    if count >= 20:
        window = closes[-20:]
        mid, deviation = statistics.fmean(window), statistics.pstdev(window)
        out['bollinger_20'] = {'middle':mid, 'upper':mid + 2*deviation, 'lower':mid - 2*deviation}
    if count >= 15:
        trs, plus, minus = [], [], []
        for prev, cur in zip(clean, clean[1:]):
            trs.append(max(cur[2] - cur[3], abs(cur[2] - prev[4]), abs(cur[3] - prev[4])))
            up, down = cur[2] - prev[2], prev[3] - cur[3]
            plus.append(up if up > down and up > 0 else 0.0)
            minus.append(down if down > up and down > 0 else 0.0)
        tr, p, m = sum(trs[:14]), sum(plus[:14]), sum(minus[:14])
        dx = []
        for i in range(13, len(trs)):
            if i > 13:
                tr = tr - tr / 14 + trs[i]
                p = p - p / 14 + plus[i]
                m = m - m / 14 + minus[i]
            # Equivalent to DX of the directional indices without division by TR.
            dx.append(100 * abs(p-m)/(p+m) if tr > 0 and p+m > 0 else 0.0)
        out['atr_14_wilder'] = tr / 14
        if len(dx) >= 14:
            value = sum(dx[:14]) / 14
            for item in dx[14:]: value = (13 * value + item) / 14
            out['adx_14_wilder'] = value
    return out
