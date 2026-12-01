#!/usr/bin/env python3
"""Offline binary-direction research, never execution or a live signal source."""
import argparse
import datetime as dt
import json
import math
from pathlib import Path
if __package__:
    from .historical_backtest import read_checked_candles
else:
    from historical_backtest import read_checked_candles


def wilson(wins, losses):
    n = wins + losses
    if not n:
        return None
    z = 1.96
    p = wins / n
    center = (p + z * z / (2 * n)) / (1 + z * z / n)
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return [max(0, center - margin), min(1, center + margin)]


def _new_bucket():
    return {'signals': 0, 'wins': 0, 'losses': 0, 'draws': 0, 'net': 0.0,
            'peak': 0.0, 'max_drawdown': 0.0, 'losing_streak': 0,
            'maximum_consecutive_losses': 0}


def simulate(candles, period, payout, fee, slip, stake, expiry_bars, delay_bars, folds, warmup=50):
    """Fixed EMA baseline, time-ordered evaluation; NO training or optimized params.

    Signal at bar close, entry after delay_bars at bar open, expiry at close of
    expiry_bars contiguous bars. No overlapping positions. A missing bar anywhere
    from signal to exit invalidates the hypothetical position. Costs are user
    assumptions. All bars up to the signal close are available as EMA warmup.
    """
    if (period <= 0 or not all(math.isfinite(x) for x in (payout, fee, slip, stake)) or
        not 0 <= payout <= 1 or not 0 <= fee < stake or slip < 0 or stake <= 0 or
        not 1 <= expiry_bars <= 100 or not 1 <= delay_bars <= 100 or
        not 2 <= folds <= 20 or warmup < 21 or len(candles) < folds * 2):
        raise ValueError('invalid model parameters or insufficient data')
    if any((candles[i][0] - candles[i - 1][0]).total_seconds() < period or
           (candles[i][0] - candles[i - 1][0]).total_seconds() % period
           for i in range(1, len(candles))):
        raise ValueError('input must have increasing period-aligned timestamps')
    buckets = [_new_bucket() for _ in range(folds)]
    fast = slow = None
    run = 0
    next_free_entry = 0
    skipped_gap = skipped_boundary = 0
    # Indicators are updated once per bar; no future price enters a signal.
    for i, bar in enumerate(candles):
        if i and (bar[0] - candles[i-1][0]).total_seconds() != period:
            fast = slow = None
            run = 0
        close = bar[4]
        fast = close if fast is None else fast + (2 / 10) * (close - fast)
        slow = close if slow is None else slow + (2 / 22) * (close - slow)
        run += 1
        entry = i + delay_bars
        exit_i = entry + expiry_bars - 1
        if run < warmup or fast == slow or exit_i >= len(candles) or entry < next_free_entry:
            continue
        # Exclude trades spanning a fold boundary, avoiding inter-fold result leakage.
        fold = min(entry * folds // len(candles), folds - 1)
        if min(exit_i * folds // len(candles), folds - 1) != fold:
            skipped_boundary += 1
            continue
        if (candles[exit_i][0] - bar[0]).total_seconds() != (exit_i - i) * period:
            skipped_gap += 1
            continue
        direction = 1 if fast > slow else -1
        entry_price = candles[entry][1] + direction * slip
        exit_price = candles[exit_i][4] - direction * slip
        if entry_price <= 0 or exit_price <= 0:
            raise ValueError('slippage makes adjusted price non-positive')
        movement = direction * (exit_price - entry_price)
        bucket = buckets[fold]
        bucket['signals'] += 1
        if movement > 0:
            bucket['wins'] += 1
            net = stake * payout - fee
            bucket['losing_streak'] = 0
        elif movement < 0:
            bucket['losses'] += 1
            net = -stake - fee
            bucket['losing_streak'] += 1
            bucket['maximum_consecutive_losses'] = max(bucket['maximum_consecutive_losses'], bucket['losing_streak'])
        else:
            bucket['draws'] += 1
            net = -fee
            bucket['losing_streak'] = 0
        bucket['net'] += net
        bucket['peak'] = max(bucket['peak'], bucket['net'])
        bucket['max_drawdown'] = max(bucket['max_drawdown'], bucket['peak'] - bucket['net'])
        next_free_entry = exit_i + 1
    for index, bucket in enumerate(buckets):
        # Fold membership is floor(index * folds / N), not randomized.
        start = (index * len(candles) + folds - 1) // folds
        end = ((index + 1) * len(candles) + folds - 1) // folds - 1
        bucket['first_entry_bar_utc'] = candles[start][0].isoformat()
        bucket['last_entry_bar_utc'] = candles[end][0].isoformat()
        decided = bucket['wins'] + bucket['losses']
        bucket['directional_accuracy_excluding_ties'] = bucket['wins'] / decided if decided else None
        bucket['wilson_95_interval_excluding_ties'] = wilson(bucket['wins'], bucket['losses'])
        bucket['mean_assumed_net_per_signal'] = bucket['net'] / bucket['signals'] if bucket['signals'] else None
        del bucket['peak'], bucket['losing_streak']
    return {'bars': len(candles), 'first_utc': candles[0][0].isoformat(), 'last_utc': candles[-1][0].isoformat(),
            'period_seconds': period, 'folds': buckets, 'skipped_gap': skipped_gap,
            'skipped_fold_boundary': skipped_boundary, 'warmup_bars': warmup,
            'assumptions': {'stake': stake, 'payout_ratio_on_win': payout, 'fee_per_signal': fee,
                            'adverse_slippage_each_side_price_units': slip, 'entry_delay_bars': delay_bars,
                            'expiry_bars': expiry_bars, 'ties_return_stake': True, 'positions_overlap': False},
            'method': 'Fixed EMA9/EMA21; no training, no optimization; chronological blocks with past-only warmup',
            'limitations': 'Hypothetical historical research, not actual trades. Source is unverified. Assumptions, price granularity and 95% interval exclude market dependence; no inference of Quotex compatibility, expected future return or profitability.'}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('csv', type=Path)
    p.add_argument('--period-seconds', type=int, required=True)
    p.add_argument('--payout', type=float, required=True, help='assumed net profit per stake on win, e.g. 0.8')
    p.add_argument('--fee', type=float, required=True, help='assumed flat fee per hypothetical signal')
    p.add_argument('--slippage', type=float, required=True, help='adverse price units on each side')
    p.add_argument('--stake', type=float, required=True)
    p.add_argument('--expiry-bars', type=int, required=True)
    p.add_argument('--delay-bars', type=int, default=1)
    p.add_argument('--folds', type=int, default=4)
    args = p.parse_args()
    try:
        candles, digest = read_checked_candles(args.csv, args.period_seconds)
        result = simulate(candles, args.period_seconds, args.payout, args.fee, args.slippage, args.stake,
                          args.expiry_bars, args.delay_bars, args.folds)
        result['input_sha256'] = digest
    except (ValueError, OSError, OverflowError) as exc:
        p.error(str(exc))
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
