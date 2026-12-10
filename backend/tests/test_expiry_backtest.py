"""Synthetic fixtures only; not live data or evidence of trading performance."""
import datetime as dt
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from expiry_backtest import simulate, wilson


def bars(count=120, gap=None):
    base = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
    out = []
    for i in range(count):
        t = base + dt.timedelta(minutes=i + (5 if gap is not None and i >= gap else 0))
        price = 1 + i * .01
        out.append((t, price, price + .02, price - .01, price + .01))
    return out


def run(data, **opts):
    args = dict(period=60, payout=.8, fee=.01, slip=0, stake=1,
                expiry_bars=1, delay_bars=1, folds=2, warmup=21)
    args.update(opts)
    return simulate(data, **args)


class ExpiryBacktestTests(unittest.TestCase):
    def test_known_results_and_explicit_costs(self):
        result = run(bars())
        for fold in result['folds']:
            self.assertEqual(fold['signals'], fold['wins'])
            self.assertEqual(fold['losses'], 0)
            self.assertAlmostEqual(fold['net'], fold['wins'] * .79)
            self.assertEqual(fold['max_drawdown'], 0)
        self.assertIsNone(wilson(0, 0))

    def test_adverse_slippage_and_no_overlapping_positions(self):
        result = run(bars(), expiry_bars=2, slip=.02, fee=0)
        for fold in result['folds']:
            self.assertEqual(fold['signals'], fold['losses'])
            self.assertEqual(fold['maximum_consecutive_losses'], fold['losses'])
            self.assertEqual(fold['max_drawdown'], fold['losses'])
        self.assertLess(sum(x['signals'] for x in result['folds']), 60)

    def test_gap_skips_and_resets_warmup(self):
        complete = run(bars())
        gapped = run(bars(gap=40), expiry_bars=3)
        self.assertGreater(gapped['skipped_gap'], 0)
        self.assertLess(sum(x['signals'] for x in gapped['folds']), sum(x['signals'] for x in complete['folds']))

    def test_future_changes_do_not_change_first_fold(self):
        original = bars()
        modified = list(original)
        for i in range(60, 120):
            t, op, hi, lo, cl = modified[i]
            modified[i] = (t, op, hi, lo, op - .005)
        self.assertEqual(run(original)['folds'][0], run(modified)['folds'][0])

    def test_bad_parameters_and_timestamp_order_rejected(self):
        for opts in ({'payout': 1.2}, {'payout': float('nan')}, {'delay_bars': 0},
                     {'expiry_bars': 0}, {'stake': 0}, {'fee': 2}, {'folds': 1}):
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                run(bars(), **opts)
        seq = bars(); seq[5] = seq[4]
        with self.assertRaises(ValueError):
            run(seq)


if __name__ == '__main__':
    unittest.main()
