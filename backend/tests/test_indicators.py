import datetime as dt
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from indicators import ema, rsi, features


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

    def test_insufficient_gapped_and_unclosed_rejected(self):
        bars = rising()
        asof = bars[-1][0] + dt.timedelta(minutes=1)
        with self.assertRaises(ValueError): features(bars[:49], 60, asof)
        with self.assertRaises(ValueError): features(bars, 60, bars[-1][0])
        bars.pop(20)
        with self.assertRaises(ValueError): features(bars, 60, asof)


if __name__ == '__main__':
    unittest.main()
