"""Synthetic shape lifecycle and persistence tests; no market claims."""
import copy
import datetime as dt
from pathlib import Path
import tempfile
import time
import unittest
from backend.dual_market_research import analyze_research_csv
from backend.pattern_history import PatternHistory
from backend.history_backup import snapshot


def data(n=8, breakout=None, gap=None):
    start = dt.datetime(2026,1,1,tzinfo=dt.timezone.utc)
    rows = ['datetime,open,high,low,close,market_type,account_context']
    for i in range(n):
        t = start + dt.timedelta(minutes=i + (1 if gap is not None and i >= gap else 0))
        if i == breakout: values = '1,2,.9,1.8'
        else: values = '1,1.2,.8,1'
        rows.append(f'{t.isoformat()},{values},NORMAL,DEMO')
    return '\n'.join(rows) + '\n'


def replay(csv):
    return {**analyze_research_csv(csv,'EUR/USD','NORMAL',60,'2026-01-02T00:00:00Z',account_context='DEMO'), 'account_context':'DEMO'}


class PatternHistoryTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name); self.path = self.root / 'patterns.db'
        self.history = PatternHistory(self.path)

    def test_causal_retest_expiry_reimport_and_recovery(self):
        short, full = replay(data(2)), replay(data())
        original = short['pattern_lifecycles'][0]
        expanded = next(r for r in full['pattern_lifecycles'] if r['id'] == original['id'])
        self.assertEqual(expanded['evidence'], original['evidence'])
        self.assertEqual(expanded['events'][:len(original['events'])], original['events'])
        self.assertEqual(expanded['status'], 'EXPIRED')
        self.assertIn('RETEST', [e['state'] for e in expanded['events']])
        self.history.record_research(short, time.time())
        self.history = PatternHistory(self.path)
        result = self.history.record_research(full, time.time())
        self.assertGreater(result['events_added'], 0)
        restored_record = next(r for r in self.history.recent('DEMO',100) if r['id'] == original['id'])
        self.assertEqual(restored_record['events'], expanded['events'])
        self.assertEqual(self.history.recent('REAL'), [])
        self.assertEqual(self.history.record_research(full, time.time())['events_added'], 0)
        snapshot('patterns', self.path, self.root / 'copy.db')
        self.assertEqual(PatternHistory(self.root / 'copy.db').recent('DEMO',100), self.history.recent('DEMO',100))

    def test_account_and_asset_separation(self):
        demo = replay(data(2))
        real = analyze_research_csv(data(2).replace(',DEMO', ',REAL'), 'EUR/USD', 'NORMAL', 60,
                                    '2026-01-02T00:00:00Z', account_context='REAL')
        real['account_context'] = 'REAL'
        other = analyze_research_csv(data(2), 'GBP/USD', 'NORMAL', 60, '2026-01-02T00:00:00Z', account_context='DEMO')
        other['account_context'] = 'DEMO'
        for value in (demo, real, other): self.history.record_research(value, time.time())
        self.assertEqual({r['asset_claim'] for r in self.history.recent('DEMO',100)}, {'EUR/USD','GBP/USD'})
        self.assertEqual({r['account_context_claim'] for r in self.history.recent('REAL',100)}, {'REAL'})
        self.assertTrue(set(r['id'] for r in self.history.recent('DEMO',100)).isdisjoint(r['id'] for r in self.history.recent('REAL',100)))
        with self.assertRaises(ValueError): snapshot('mtf', self.path, self.root / 'wrong-kind.db')

    def test_invalidation_gap_and_conflicting_import(self):
        short = replay(data(2)); expanded = replay(data(3, breakout=2))
        ident = short['pattern_lifecycles'][0]['id']
        self.assertEqual(next(r for r in expanded['pattern_lifecycles'] if r['id'] == ident)['status'], 'INVALIDATED')
        gap = replay(data(4, gap=2))
        self.assertEqual(next(r for r in gap['pattern_lifecycles'] if r['id'] == ident)['status'], 'UNRESOLVED')
        self.history.record_research(expanded, time.time())
        conflicting = replay(data(4))
        with self.assertRaisesRegex(ValueError, 'conflicting immutable'): self.history.record_research(conflicting, time.time())
        self.assertEqual(next(r for r in self.history.recent('DEMO',100) if r['id'] == ident)['status'], 'INVALIDATED')
        forged = copy.deepcopy(short); forged['pattern_lifecycles'][0]['market_type_claim'] = 'OTC'
        with self.assertRaises(ValueError): self.history.record_research(forged, time.time())
        with self.assertRaises(ValueError): self.history.recent('UNKNOWN')


if __name__ == '__main__': unittest.main()
