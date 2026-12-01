"""Synthetic CSV fixtures test comparison logic, not real provider performance."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from compare_candles import compare

HEADER = 'datetime,asset,market_type,timeframe_seconds,open,high,low,close\n'


def row(minute, close='1.10', pair='EUR/USD', kind='NORMAL', period=60):
    return f'2026-01-01T00:{minute:02d}:00Z,{pair},{kind},{period},1.00,1.20,0.90,{close}\n'


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ref = Path(self.tmp.name) / 'reference.csv'
        self.candidate = Path(self.tmp.name) / 'candidate.csv'

    def files(self, a, b):
        self.ref.write_text(HEADER + a, encoding='utf-8')
        self.candidate.write_text(HEADER + b, encoding='utf-8')

    def compare(self, **kwargs):
        args = dict(asset='EUR/USD', kind='NORMAL', period=60, cutoff='2026-01-01T00:10:00Z')
        args.update(kwargs)
        return compare(self.ref, self.candidate, **args)

    def test_reports_matched_differences_and_missing_without_approving(self):
        self.files(row(0) + row(1) + row(2) + row(3), row(0, '1.11') + row(2) + row(3))
        result = self.compare()
        self.assertEqual(result['verdict'], 'NOT_VERIFIED')
        self.assertEqual(result['matched_bars'], 3)
        self.assertEqual(result['reference_only_in_overlap'], 1)
        self.assertEqual(result['candidate']['gap_boundaries'], 1)
        self.assertEqual(result['absolute_price_differences']['close']['exact_matches'], 2)
        self.assertEqual(result['absolute_price_differences']['close']['max_absolute_difference'], '0.01')
        self.assertEqual(len(result['reference']['sha256']), 64)

    def test_decimal_precision_is_preserved(self):
        self.files(row(0, '1.00000000000000000000') + row(1),
                   row(0, '1.00000000000000000001') + row(1))
        result = self.compare()
        self.assertEqual(result['absolute_price_differences']['close']['exact_matches'], 1)
        self.assertEqual(result['absolute_price_differences']['close']['max_absolute_difference'], '1E-20')

    def test_rejects_wrong_market_pair_or_timeframe(self):
        for bad in (row(1, pair='GBP/USD'), row(1, kind='OTC'), row(1, period=300)):
            self.files(row(0) + row(1), row(0) + bad)
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.compare()

    def test_rejects_unclosed_duplicate_malformed_and_no_overlap(self):
        for bad, kwargs in ((row(0) + row(0), {}), (row(0) + row(1, '2.00'), {}),
                            (row(3) + row(4), {}), (row(0) + row(1), {'cutoff': '2026-01-01T00:01:00Z'}),
                            (row(0) + row(1), {'cutoff': '2026-01-01T00:10:00'})):
            self.files(row(0) + row(1), bad)
            with self.subTest(bad=bad, kwargs=kwargs), self.assertRaises(ValueError):
                self.compare(**kwargs)

    def test_cli_outputs_json_without_disclosing_paths_or_enabling_signals(self):
        self.files(row(0) + row(1), row(0) + row(1))
        script = Path(__file__).resolve().parents[1] / 'compare_candles.py'
        output = subprocess.check_output([sys.executable, str(script), str(self.ref), str(self.candidate),
                                          '--asset', 'EUR/USD', '--market-type', 'NORMAL',
                                          '--period-seconds', '60', '--as-of', '2026-01-01T00:10:00Z'], text=True)
        self.assertEqual(json.loads(output)['verdict'], 'NOT_VERIFIED')
        self.assertNotIn(self.tmp.name, output)


if __name__ == '__main__':
    unittest.main()
