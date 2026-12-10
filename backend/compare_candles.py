#!/usr/bin/env python3
"""Compare two user-provided historical OHLC files; this does not enable signals.

CSV claims and selected cutoff are not proof of identity, authorization, live
feed behavior or broker compatibility. See docs/candle-comparison.md.
"""
import argparse
import csv
import datetime as dt
from decimal import Decimal, InvalidOperation, localcontext
import hashlib
import io
import json
import math
from pathlib import Path
import re

REQUIRED = {'datetime', 'asset', 'market_type', 'timeframe_seconds', 'open', 'high', 'low', 'close'}
PAIR = re.compile(r'^[A-Z]{3}/[A-Z]{3,4}$')
MAX_BYTES = 64 * 1024 * 1024


def utc_time(value):
    try:
        parsed = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError('timezone required')
        return parsed.astimezone(dt.timezone.utc)
    except (AttributeError, TypeError, ValueError, OverflowError) as exc:
        raise ValueError('invalid timestamp with timezone') from exc


def load(path, asset, kind, period, cutoff):
    """Read a bounded CSV snapshot once, check every row and hash those bytes."""
    with open(path, 'rb') as f:
        raw = f.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError('file exceeds 64 MiB')
    digest = hashlib.sha256(raw).hexdigest()
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeError as exc:
        raise ValueError('CSV must be UTF-8') from exc
    reader = csv.DictReader(io.StringIO(text, newline=''))
    if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames) or not REQUIRED <= set(reader.fieldnames):
        raise ValueError('missing or duplicate CSV columns')
    rows = {}
    previous = None
    gaps = 0
    for line, row in enumerate(reader, 2):
        try:
            t = utc_time(row['datetime'])
            if row['asset'] != asset or row['market_type'] != kind or int(row['timeframe_seconds']) != period:
                raise ValueError('row identity/timeframe mismatch')
            seconds = t.timestamp()
            if seconds % period:
                raise ValueError('candle timestamp is not UTC-period aligned')
            if t + dt.timedelta(seconds=period) > cutoff:
                raise ValueError('candle is not closed at declared cutoff')
            if previous is not None:
                delta = (t - previous).total_seconds()
                if delta <= 0 or delta % period:
                    raise ValueError('timestamps must increase in period multiples')
                if delta != period:
                    gaps += 1
            prices = tuple(Decimal(row[k]) for k in ('open', 'high', 'low', 'close'))
            if not all(p.is_finite() and p > 0 and -20 <= p.adjusted() <= 20 and
                       p.as_tuple().exponent >= -20 and len(p.as_tuple().digits) <= 30 for p in prices):
                raise ValueError('prices must be positive, finite and within supported range')
            op, high, low, close = prices
            if high < max(op, low, close) or low > min(op, high, close):
                raise ValueError('invalid OHLC range')
            rows[t] = prices
            previous = t
        except (ValueError, TypeError, KeyError, OverflowError, InvalidOperation) as exc:
            raise ValueError(f'line {line}: {exc}') from exc
    if len(rows) < 2:
        raise ValueError('at least two bars required per file')
    return rows, {'sha256': digest, 'bars': len(rows), 'gap_boundaries': gaps,
                  'first_utc': min(rows).isoformat(), 'last_utc': max(rows).isoformat()}


def compare(reference, candidate, asset, kind, period, cutoff):
    if not isinstance(asset, str) or not PAIR.fullmatch(asset) or kind not in ('NORMAL', 'OTC'):
        raise ValueError('an exact uppercase pair and explicit NORMAL/OTC type are required')
    if isinstance(period, bool) or not isinstance(period, int) or not 1 <= period <= 86400:
        raise ValueError('period must be 1..86400 seconds')
    cutoff = utc_time(cutoff)
    a, info_a = load(reference, asset, kind, period, cutoff)
    b, info_b = load(candidate, asset, kind, period, cutoff)
    common = sorted(a.keys() & b.keys())
    if not common:
        raise ValueError('no matching timestamps; no comparison made')
    # Missing timestamps are also counted only within the actual time overlap.
    overlap_start = max(min(a), min(b))
    overlap_end = min(max(a), max(b))
    a_overlap = {t for t in a if overlap_start <= t <= overlap_end}
    b_overlap = {t for t in b if overlap_start <= t <= overlap_end}
    metrics = {}
    with localcontext() as ctx:
        ctx.prec = 80  # Retain supported price precision and sums across bounded CSVs.
        for i, name in enumerate(('open', 'high', 'low', 'close')):
            diffs = sorted(abs(a[t][i] - b[t][i]) for t in common)
            metrics[name] = {'exact_matches': sum(x == 0 for x in diffs),
                             'mean_absolute_difference': str(sum(diffs) / len(diffs)),
                             'p95_absolute_difference': str(diffs[math.ceil(len(diffs) * .95) - 1]),
                             'max_absolute_difference': str(diffs[-1])}
    return {'verdict': 'NOT_VERIFIED', 'asset_claim': asset, 'market_type_claim': kind,
            'period_seconds': period, 'declared_cutoff_utc': cutoff.isoformat(),
            'reference': info_a, 'candidate': info_b, 'matched_bars': len(common),
            'overlap_start_utc': overlap_start.isoformat(), 'overlap_end_utc': overlap_end.isoformat(),
            'reference_only_in_overlap': len(a_overlap - b_overlap),
            'candidate_only_in_overlap': len(b_overlap - a_overlap),
            'reference_only_total': len(a.keys() - b.keys()),
            'candidate_only_total': len(b.keys() - a.keys()),
            'absolute_price_differences': metrics,
            'limitations': 'Offline claimed identities and historical bars only; not authorization, real-time latency, price-source equivalence, broker compatibility or trading approval.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reference', type=Path)
    parser.add_argument('candidate', type=Path)
    parser.add_argument('--asset', required=True, help='exact uppercase pair, e.g. EUR/USD')
    parser.add_argument('--market-type', choices=('NORMAL', 'OTC'), required=True)
    parser.add_argument('--period-seconds', type=int, required=True)
    parser.add_argument('--as-of', required=True, help='declared cutoff with timezone; all bars must be closed')
    args = parser.parse_args()
    try:
        result = compare(args.reference, args.candidate, args.asset, args.market_type, args.period_seconds, args.as_of)
    except (OSError, ValueError, csv.Error) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
