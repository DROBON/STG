"""Synthetic data only; no market, account or source verification."""
import unittest
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from backend.dual_market_research import analyze_research_csv

PRIMARY = ('datetime,open,high,low,close,market_type,account_context\n'
           '2026-01-01T00:04:00Z,1,1.2,.9,1.1,NORMAL,DEMO\n'
           '2026-01-01T00:05:00Z,1,1.2,.9,1.1,NORMAL,DEMO\n'
           '2026-01-01T00:06:00Z,1,1.2,.9,1.1,NORMAL,DEMO\n')
SECOND = ('datetime,open,high,low,close,market_type,account_context\n'
          '2026-01-01T00:00:00Z,1,1.2,.9,1.1,NORMAL,DEMO\n'
          '2026-01-01T00:05:00Z,1.1,1.2,.9,1,NORMAL,DEMO\n')


def run(primary=PRIMARY, second=SECOND, **kw):
    return analyze_research_csv(primary, 'EUR/USD', 'NORMAL', 60, '2026-01-02T00:00:00Z',
                                account_context='DEMO', context_csv=second, context_period_seconds=300, **kw)


class MultiTimeframeReplayTest(unittest.TestCase):
    def test_replay_comparison_is_causal_unconfirmed_and_missing(self):
        report = run()
        mtf = [c['context_hypotheses']['multi_timeframe'] for c in report['cycles']]
        self.assertEqual([v['status'] for v in mtf], ['AGREE','AGREE','AGREE'])
        self.assertTrue(all(v['decision'] == 'BLOCK' and v['confirmation'] == 'UNCONFIRMED' for v in mtf))
        later = PRIMARY + ''.join(f'2026-01-01T00:0{i}:00Z,1,1.2,.9,1.1,NORMAL,DEMO\n' for i in (7,8,9))
        final = run(later)
        self.assertEqual(final['cycles'][:3], report['cycles'][:3])
        self.assertEqual(final['cycles'][-1]['context_hypotheses']['multi_timeframe']['status'], 'DISAGREE')
        changed_future = SECOND.replace('1.1,1.2,.9,1,NORMAL', '1,1.2,.9,1.1,NORMAL')
        self.assertEqual(run(second=changed_future)['cycles'][:3], report['cycles'][:3])
        missing = run(second=SECOND.splitlines()[0] + '\n' + SECOND.splitlines()[2] + '\n')
        self.assertEqual(missing['cycles'][0]['context_hypotheses']['multi_timeframe']['status'], 'UNKNOWN')

    def test_cli_second_csv_and_invalid_scope(self):
        with tempfile.TemporaryDirectory() as directory:
            a, b = Path(directory) / 'a.csv', Path(directory) / 'b.csv'
            a.write_text(PRIMARY); b.write_text(SECOND)
            command = [sys.executable, '-m', 'backend.candle_replay', str(a), '--asset', 'EUR/USD', '--market-type', 'NORMAL',
                       '--account-context', 'DEMO', '--period-seconds', '60', '--as-of', '2026-01-02T00:00:00Z',
                       '--dual-market-research', '--context-csv', str(b), '--context-period-seconds', '300']
            result = subprocess.run(command, capture_output=True, text=True, check=True)
            report = json.loads(result.stdout)
            self.assertEqual(report['cycles'][0]['context_hypotheses']['multi_timeframe']['status'], 'AGREE')
            self.assertEqual(report['signal'], 'BLOCK')
            b.write_text(SECOND.replace('NORMAL,DEMO', 'OTC,DEMO', 1))
            self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)

    def test_mixed_identity_or_bad_secondary_rejected(self):
        for bad in (SECOND.replace('NORMAL,DEMO', 'OTC,DEMO', 1), SECOND.replace('NORMAL,DEMO','NORMAL,REAL',1),
                    SECOND + SECOND.splitlines()[1] + '\n', SECOND.replace('1,1.2,.9,1.1', '1,.8,.9,1.1', 1)):
            with self.subTest(bad=bad), self.assertRaises(ValueError): run(second=bad)
        with self.assertRaises(ValueError):
            analyze_research_csv(PRIMARY, 'EUR/USD', 'NORMAL', 60, account_context='DEMO', context_csv=SECOND)


if __name__ == '__main__': unittest.main()
