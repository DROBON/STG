"""Synthetic fixtures are exclusively for tests, never displayed as live data."""
import datetime as dt
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from historical_backtest import read_candles, backtest
from market_data import parse_twelve_data, fetch_twelve_data, FeedUnavailable


class ResearchTests(unittest.TestCase):
    def csvfile(self, lines):
        f = tempfile.NamedTemporaryFile('w', delete=False)
        self.addCleanup(lambda: os.unlink(f.name))
        with f:
            f.write('datetime,open,high,low,close\n' + lines)
        return f.name

    def test_csv_rejects_duplicates_invalid_ohlc_and_naive_time(self):
        row = '2026-01-01T00:00:00+00:00,1,2,0.5,1\n'
        for content in (row + row, '2026-01-01T00:00:00+00:00,1,0.9,0.5,1\n',
                        '2026-01-01T00:00:00,1,2,0.5,1\n'):
            with self.subTest(content=content), self.assertRaises(ValueError):
                read_candles(self.csvfile(content), 60)

    def test_no_future_signal_leak_and_gap_resets(self):
        start = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
        rows = []
        for i in range(120):
            t = start + dt.timedelta(minutes=i + (10 if i >= 60 else 0))
            p = 1 + i * 0.001
            rows.append((t, p, p+0.002, p-0.002, p+0.001))
        result = backtest(rows)
        self.assertEqual(result['gap_boundaries'], 1)
        # 10 contiguous eligible entries in each segment after each 50-bar warmup.
        self.assertEqual(sum(s['evaluated'] for s in result['segments'].values()), 20)
        altered = list(rows)
        t, op, hi, lo, cl = altered[-1]
        altered[-1] = (t, op, hi, lo, op - .001)
        other = backtest(altered)
        self.assertEqual(result['segments']['in_sample'], other['segments']['in_sample'])
        self.assertEqual(result['segments']['out_of_sample']['evaluated'], other['segments']['out_of_sample']['evaluated'])
        self.assertEqual(other['segments']['out_of_sample']['incorrect'], 1)

    def payload(self):
        return {'meta': {'symbol': 'EUR/USD', 'interval': '1min', 'exchange_timezone': 'UTC'},
                'values': [{'datetime': '2026-01-01 00:00:00', 'open': '1', 'high': '2', 'low': '.5', 'close': '1.1'}]}

    def test_feed_fails_closed_and_never_claims_broker_compatibility(self):
        now = dt.datetime(2026, 1, 1, 0, 1, 30, tzinfo=dt.timezone.utc).timestamp()
        payload = self.payload()
        self.assertFalse(parse_twelve_data(payload, 'EUR/USD', '1min', now)['broker_compatible'])
        for p, timestamp in ((payload, now + 300), ({**payload, 'meta': {**payload['meta'], 'symbol': 'GBP/USD'}}, now)):
            with self.assertRaises(FeedUnavailable):
                parse_twelve_data(p, 'EUR/USD', '1min', timestamp)
        with self.assertRaises(FeedUnavailable):
            fetch_twelve_data('EUR/USD', 'OTC')
        with patch.dict(os.environ, {}, clear=True), self.assertRaises(FeedUnavailable):
            fetch_twelve_data('EUR/USD', 'NORMAL')

    def test_adapter_network_failure_hides_key_and_never_falls_back(self):
        from urllib.error import URLError
        with patch.dict(os.environ, {'TWELVE_DATA_API_KEY': 'private-test-key'}), \
             patch('market_data.build_opener') as opener:
            opener.return_value.open.side_effect = URLError('private-test-key')
            with self.assertRaises(FeedUnavailable) as err:
                fetch_twelve_data('EUR/USD', 'NORMAL')
            self.assertNotIn('private-test-key', str(err.exception))

    def test_feed_rejects_gaps_without_filling(self):
        payload = self.payload()
        later = dict(payload['values'][0], datetime='2026-01-01 00:02:00')
        payload['values'].append(later)
        now = dt.datetime(2026, 1, 1, 0, 3, 30, tzinfo=dt.timezone.utc).timestamp()
        with self.assertRaises(FeedUnavailable):
            parse_twelve_data(payload, 'EUR/USD', '1min', now)

    def test_unclosed_and_duplicate_bars_rejected(self):
        payload = self.payload()
        t = dt.datetime(2026, 1, 1, 0, 0, 30, tzinfo=dt.timezone.utc).timestamp()
        with self.assertRaises(FeedUnavailable):
            parse_twelve_data(payload, 'EUR/USD', '1min', t)
        payload['values'].append(dict(payload['values'][0]))
        with self.assertRaises(FeedUnavailable):
            parse_twelve_data(payload, 'EUR/USD', '1min', t + 60)


if __name__ == '__main__':
    unittest.main()
