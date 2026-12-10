#!/usr/bin/env python3
"""Offline research only: chronological EMA baseline over a user-supplied OHLC CSV.

No live feed, broker identity, trading, or model fitting. Entry/exit assumptions
are illustrative and omit execution latency, spread, payout, and other costs.
"""
import argparse
import csv
import datetime as dt
import hashlib
import json
import math
from pathlib import Path


def read_candles(path, period):
    if period <= 0:
        raise ValueError('period must be positive')
    candles = []
    with open(path, newline='', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames or not {'datetime', 'open', 'high', 'low', 'close'} <= set(reader.fieldnames):
            raise ValueError('CSV requires datetime,open,high,low,close')
        for line, row in enumerate(reader, 2):
            try:
                t = dt.datetime.fromisoformat(row['datetime'].replace('Z', '+00:00'))
                if t.tzinfo is None or t.utcoffset() is None:
                    raise ValueError('timezone required')
                t = t.astimezone(dt.timezone.utc)
                values = tuple(float(row[k]) for k in ('open', 'high', 'low', 'close'))
                op, high, low, close = values
                if not all(math.isfinite(v) and v > 0 for v in values):
                    raise ValueError('prices must be positive and finite')
                if high < max(op, close, low) or low > min(op, close, high):
                    raise ValueError('invalid OHLC range')
                if candles:
                    delta = (t - candles[-1][0]).total_seconds()
                    if delta <= 0 or delta < period or delta % period:
                        raise ValueError('timestamps must increase in period multiples')
                candles.append((t, op, high, low, close))
            except (ValueError, TypeError, KeyError, OverflowError) as exc:
                raise ValueError(f'line {line}: {exc}') from exc
    if len(candles) < 2:
        raise ValueError('at least two candles required')
    return candles


def read_checked_candles(path, period):
    """Detect accidental file modification while loading; not an authenticity proof."""
    def digest():
        with open(path, 'rb') as f:
            return hashlib.file_digest(f, 'sha256').hexdigest()
    before = digest()
    candles = read_candles(path, period)
    if before != digest():
        raise ValueError('input changed while reading')
    return candles, before


def summarize():
    return {'evaluated': 0, 'up_correct': 0, 'down_correct': 0, 'incorrect': 0, 'ties': 0}


def backtest(candles, period=60, split=0.7, warmup=50):
    """Signal at close[i]; enter open[i+1], exit close[i+1]; reset at gaps.

    The split is by next-bar entry index, not a randomized split. Historical
    prefix may warm up the test segment but cannot see any later bar. A gap
    blocks the next-bar trade and resets indicator state. Flat EMA => no trade.
    """
    if not 0 < split < 1 or warmup < 21 or len(candles) < 2:
        raise ValueError('invalid split, warmup, or input')
    boundary = int(len(candles) * split)
    if boundary < 1 or boundary >= len(candles):
        raise ValueError('split requires both segments')
    groups = {'in_sample': summarize(), 'out_of_sample': summarize()}
    fast = slow = None
    run = gaps = 0
    for i, current in enumerate(candles):
        if i and (current[0] - candles[i-1][0]).total_seconds() != period:
            gaps += 1
            fast = slow = None
            run = 0
        close = current[4]
        fast = close if fast is None else fast + (2 / 10) * (close - fast)
        slow = close if slow is None else slow + (2 / 22) * (close - slow)
        run += 1
        if i + 1 == len(candles) or run < warmup or fast == slow:
            continue
        nxt = candles[i+1]
        if (nxt[0] - current[0]).total_seconds() != period:
            continue
        bucket = groups['in_sample' if i + 1 < boundary else 'out_of_sample']
        bucket['evaluated'] += 1
        change = nxt[4] - nxt[1]
        if change == 0:
            bucket['ties'] += 1
        elif (fast > slow and change > 0):
            bucket['up_correct'] += 1
        elif (fast < slow and change < 0):
            bucket['down_correct'] += 1
        else:
            bucket['incorrect'] += 1
    for bucket in groups.values():
        decided = bucket['evaluated'] - bucket['ties']
        bucket['directional_accuracy_excluding_ties'] = ((bucket['up_correct'] + bucket['down_correct']) / decided if decided else None)
    return {'bars': len(candles), 'first_utc': candles[0][0].isoformat(),
            'last_utc': candles[-1][0].isoformat(), 'period_seconds': period,
            'gap_boundaries': gaps, 'out_of_sample_start_utc': candles[boundary][0].isoformat(),
            'warmup_bars_after_each_gap': warmup, 'segments': groups}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('csv', type=Path, help='local chronological OHLC CSV; timestamps must include timezone')
    parser.add_argument('--period-seconds', type=int, default=60)
    parser.add_argument('--split', type=float, default=0.7)
    parser.add_argument('--features', action='store_true', help='also report descriptive features for the last contiguous segment')
    args = parser.parse_args()
    try:
        candles, digest = read_checked_candles(args.csv, args.period_seconds)
        result = backtest(candles, args.period_seconds, args.split)
        if args.features:
            if __package__:
                from .indicators import features
            else:
                from indicators import features
            start = len(candles) - 1
            while start > 0 and (candles[start][0] - candles[start - 1][0]).total_seconds() == args.period_seconds:
                start -= 1
            segment = candles[start:]
            if len(segment) >= 50:
                result['descriptive_features'] = features(segment, args.period_seconds,
                    candles[-1][0] + dt.timedelta(seconds=args.period_seconds))
            else:
                result['descriptive_features'] = {'status': 'UNAVAILABLE', 'reason': 'fewer than 50 contiguous bars'}
        result['sha256'] = digest
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    result['method'] = 'EMA(9,21), close signal, next bar open-to-close; chronological split; no fitted parameters'
    result['limitations'] = 'Offline external data only; no proof of Quotex match; ignores payout, spread, latency, costs and fill uncertainty; not profit or trading advice.'
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
