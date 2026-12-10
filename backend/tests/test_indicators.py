import datetime as dt
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from indicators import ema, rsi, features, technical_snapshot


def rising(count=60):
    start = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
    result = []
    for i in range(count):
        op = 1 + i * .01
        result.append((start + dt.timedelta(minutes=i), op, op + .015, op - .01, op + .01))
    return result


class IndicatorTests(unittest.TestCase):
    def test_ema_and_rsi_known_series(self):
        self.assertEqual(ema([1, 2, 3], 3), [1, 1.5, 2.25])
        self.assertEqual(rsi([1] * 15), 50)
        self.assertEqual(rsi(list(range(1, 16))), 100)
        self.assertEqual(rsi(list(range(15, 0, -1))), 0)

    def test_features_are_descriptive_and_do_not_use_current_bar_as_prior_level(self):
        bars = rising()
        asof = bars[-1][0] + dt.timedelta(minutes=1)
        out = features(bars, 60, asof)
        self.assertEqual(out['signal'], 'WAIT')
        self.assertEqual(out['status'], 'HISTORICAL_UNVERIFIED')
        self.assertEqual(out['prior_20_high'], max(c[2] for c in bars[-21:-1]))
        self.assertTrue(out['close_above_prior_high'])
        self.assertGreater(out['ema_9'], out['ema_21'])

    def test_technical_warmups_known_flat_and_trend(self):
        bars = rising(210)
        def snap(n): return technical_snapshot(bars[:n], 60, bars[n-1][0] + dt.timedelta(minutes=1))
        self.assertIsNone(snap(8)['ema_9'])
        self.assertIsNotNone(snap(9)['ema_9'])
        self.assertIsNone(snap(19)['bollinger_20'])
        self.assertIsNone(snap(33)['macd'])
        self.assertIsNotNone(snap(34)['macd'])
        self.assertIsNone(snap(199)['ema_200'])
        self.assertIsNotNone(snap(200)['ema_200'])
        self.assertIsNone(snap(14)['atr_14_wilder'])
        self.assertIsNone(snap(27)['adx_14_wilder'])
        self.assertAlmostEqual(snap(28)['adx_14_wilder'], 100.0)
        self.assertAlmostEqual(snap(15)['atr_14_wilder'], .025)
        start = bars[0][0]
        flat = [(start + dt.timedelta(minutes=i), 1., 1., 1., 1.) for i in range(34)]
        out = technical_snapshot(flat, 60, start + dt.timedelta(minutes=34))
        self.assertEqual(out['rsi_14'], 50)
        self.assertEqual(out['adx_14_wilder'], 0)
        self.assertEqual(out['atr_14_wilder'], 0)
        self.assertEqual(out['bollinger_20'], {'middle':1., 'upper':1., 'lower':1.})
        self.assertEqual(out['macd'], {'line':0., 'signal':0., 'histogram':0.})
        self.assertEqual(out['signal'], 'BLOCK')

    def test_technical_rejects_malformed_gaps_future_and_nonfinite(self):
        bars = rising(35); cutoff = bars[-1][0] + dt.timedelta(minutes=1)
        for invalid in (bars[:10] + bars[11:], bars + [bars[-1]], [(*bars[0][:4], float('nan'))],
                        [(*bars[0][:4], True)]):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError): technical_snapshot(invalid, 60, cutoff)
        with self.assertRaises(ValueError): technical_snapshot(bars, 60, bars[-1][0])
        with self.assertRaises(ValueError): technical_snapshot(bars, True, cutoff)
        with self.assertRaises(ValueError): technical_snapshot(bars, 60, cutoff.replace(tzinfo=None))
        prefix = technical_snapshot(bars[:30], 60, bars[29][0] + dt.timedelta(minutes=1))
        mutated = bars[:30] + [(b[0], 2., 3., 1., 2.) for b in bars[30:]]
        self.assertEqual(prefix, technical_snapshot(mutated[:30], 60, bars[29][0] + dt.timedelta(minutes=1)))

    def test_insufficient_gapped_and_unclosed_rejected(self):
        bars = rising()
        asof = bars[-1][0] + dt.timedelta(minutes=1)
        with self.assertRaises(ValueError): features(bars[:49], 60, asof)
        with self.assertRaises(ValueError): features(bars, 60, bars[-1][0])
        bars.pop(20)
        with self.assertRaises(ValueError): features(bars, 60, asof)


if __name__ == '__main__':
    unittest.main()
