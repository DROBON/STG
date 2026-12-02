"""Synthetic replay and private storage tests, not source authentication."""
import copy
import json
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from backend.history_backup import snapshot
from backend.multi_timeframe_history import MultiTimeframeHistory
from backend.tests.test_multi_timeframe_replay import run, SECOND


def report():
    return {**run(), 'account_context':'DEMO'}


class MultiTimeframeHistoryTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'history.db'
        self.history = MultiTimeframeHistory(self.path)

    def test_persist_deduplicate_reopen_and_backup_restore(self):
        data = report()
        self.assertEqual(self.history.record_research(data, time.time()), {'inserted':3,'existing':0,'episodes_inserted':0,'events_added':0})
        self.assertEqual(self.history.record_research(data, time.time()), {'inserted':0,'existing':3,'episodes_inserted':0,'events_added':0})
        reopened = MultiTimeframeHistory(self.path)
        self.assertEqual(len(reopened.recent('DEMO')), 3)
        self.assertEqual(reopened.recent('REAL'), [])
        backup, restored = self.path.with_name('backup.db'), self.path.with_name('restored.db')
        snapshot('mtf', self.path, backup); snapshot('mtf', backup, restored)
        self.assertEqual(MultiTimeframeHistory(restored).recent('DEMO'), reopened.recent('DEMO'))
        self.assertEqual(MultiTimeframeHistory(restored).recent('REAL'), [])

    def test_account_and_asset_separation(self):
        from backend.dual_market_research import analyze_research_csv
        from backend.tests.test_multi_timeframe_replay import PRIMARY
        demo = report()
        real = analyze_research_csv(PRIMARY.replace(',DEMO', ',REAL'), 'EUR/USD', 'NORMAL', 60, '2026-01-02T00:00:00Z',
                                    account_context='REAL', context_csv=SECOND.replace(',DEMO', ',REAL'), context_period_seconds=300)
        real['account_context'] = 'REAL'
        other = analyze_research_csv(PRIMARY, 'GBP/USD', 'NORMAL', 60, '2026-01-02T00:00:00Z',
                                     account_context='DEMO', context_csv=SECOND, context_period_seconds=300)
        other['account_context'] = 'DEMO'
        for item in (demo, real, other): self.history.record_research(item, time.time())
        self.assertEqual({r['evidence']['asset_claim'] for r in self.history.recent('DEMO')}, {'EUR/USD','GBP/USD'})
        self.assertEqual({r['evidence']['account_context_claim'] for r in self.history.recent('REAL')}, {'REAL'})
        with self.assertRaises(ValueError): snapshot('patterns', self.path, self.path.with_name('wrong-kind.db'))

    def test_scope_tampering_conflicting_replay_and_atomicity(self):
        data = report(); self.history.record_research(data, time.time())
        before = self.history.recent('DEMO')
        modified = run(second=SECOND.replace('1,1.2,.9,1.1,NORMAL', '1.1,1.2,.9,1,NORMAL', 1))
        with self.assertRaisesRegex(ValueError, 'conflicting immutable'): self.history.record_research({**modified, 'account_context':'DEMO'}, time.time())
        self.assertEqual(self.history.recent('DEMO'), before)
        for mutate in ('market', 'account', 'checksum', 'future'):
            forged = copy.deepcopy(data)
            context = forged['cycles'][0]['context_hypotheses']['multi_timeframe']
            if mutate == 'market': context['evidence']['market_type_claim'] = 'OTC'
            elif mutate == 'account': context['evidence']['account_context_claim'] = 'REAL'
            elif mutate == 'checksum': context['evidence_sha256'] = '0' * 64
            else: context['evidence']['as_of'] = '2026-01-01T01:00:00+00:00'
            with self.subTest(mutate=mutate), self.assertRaises(ValueError): self.history.record_research(forged, time.time())
        self.assertEqual(self.history.recent('DEMO'), before)
        with self.assertRaises(ValueError): self.history.recent('UNKNOWN')

    def test_disagreement_lifecycle_extension_expiry_gap_and_conflict(self):
        from backend.dual_market_research import analyze_research_csv
        def primary(n):
            header = 'datetime,open,high,low,close,market_type,account_context\n'
            return header + ''.join(f'2026-01-01T00:{i:02d}:00Z,1,1.2,.9,1.1,NORMAL,DEMO\n' for i in range(5,5+n))
        down = ('datetime,open,high,low,close,market_type,account_context\n'
                '2026-01-01T00:00:00Z,1.1,1.2,.9,1,NORMAL,DEMO\n'
                '2026-01-01T00:05:00Z,1.1,1.2,.9,1,NORMAL,DEMO\n')
        def make(n, secondary):
            r = analyze_research_csv(primary(n),'EUR/USD','NORMAL',60,'2026-01-02T00:00:00Z',
                                     account_context='DEMO',context_csv=secondary,context_period_seconds=300)
            r['account_context'] = 'DEMO'; return r
        short = make(2,down); full = make(6,down)
        first = short['multi_timeframe_disagreements'][0]
        extended = full['multi_timeframe_disagreements'][0]
        self.assertEqual(first['status'], 'UNRESOLVED')
        self.assertEqual(extended['status'], 'EXPIRED')
        self.assertEqual(extended['events'][0], first['events'][0])
        self.history.record_research(short,time.time())
        self.history = MultiTimeframeHistory(self.path)
        self.history.record_research(full,time.time())
        episode = next(x for x in self.history.recent_episodes('DEMO') if x['id'] == first['id'])
        self.assertEqual(episode['status'], 'EXPIRED')
        self.assertEqual(episode['events'], extended['events'])
        self.assertEqual(self.history.recent_episodes('REAL'), [])
        snapshot('mtf', self.path, self.path.with_name('episode-copy.db'))
        self.assertEqual(MultiTimeframeHistory(self.path.with_name('episode-copy.db')).recent_episodes('DEMO'), self.history.recent_episodes('DEMO'))
        agreement = down.replace('00:05:00Z,1.1,1.2,.9,1,', '00:05:00Z,1,1.2,.9,1.1,')
        resolved = make(6,agreement)
        self.assertEqual(resolved['multi_timeframe_disagreements'][0]['status'], 'INVALIDATED')
        with self.assertRaisesRegex(ValueError, 'conflicting immutable'): self.history.record_research(resolved,time.time())
        gap = make(6,down.splitlines()[0] + '\n' + down.splitlines()[1] + '\n')
        self.assertEqual(gap['multi_timeframe_disagreements'][0]['status'], 'UNRESOLVED')

    def test_forged_database_payload_rejected_on_read(self):
        self.history.record_research(report(), time.time())
        with sqlite3.connect(self.path) as db:
            payload = json.loads(db.execute('SELECT payload FROM snapshots LIMIT 1').fetchone()[0])
            payload['evidence']['market_type_claim'] = 'OTC'
            db.execute('UPDATE snapshots SET payload=?', (json.dumps(payload),))
        with self.assertRaises(ValueError): self.history.recent('DEMO')


if __name__ == '__main__': unittest.main()
