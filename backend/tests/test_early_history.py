"""Offline synthetic persistence tests; no live account or broker verification."""
import copy
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest

from backend.detection_history import EarlyResearchHistory
from backend.dual_market_research import analyze_research_csv
from backend.tests.test_early_research import dataset


def report(count=60, account='DEMO'):
    r = analyze_research_csv(dataset(count), 'EUR/USD', 'NORMAL', 60, '2026-01-02T00:00:00Z', account_context=account)
    r['account_context'] = account
    return r


class EarlyHistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'early.sqlite3'
        self.history = EarlyResearchHistory(self.path)
        self.now = time.time()

    def test_persistence_idempotence_future_append_and_account_partition(self):
        first, longer = report(55), report(60)
        self.assertTrue(first['early_research']['records'])
        self.assertEqual(self.history.record_research(first, self.now)['inserted'], 1)
        self.assertEqual(self.history.record_research(longer, self.now)['existing'], 1)
        self.assertEqual(self.history.record_research(report(60, 'REAL'), self.now)['inserted'], 1)
        reopened = EarlyResearchHistory(self.path)
        demo, real = reopened.recent('DEMO'), reopened.recent('REAL')
        self.assertEqual(len(demo), 1); self.assertEqual(len(real), 1)
        self.assertNotEqual(demo[0]['prediction_id'], real[0]['prediction_id'])
        self.assertEqual(demo[0]['decision'], 'BLOCK'); self.assertIsNone(demo[0]['probability'])
        self.assertNotIn('outcome', demo[0]); self.assertEqual(demo[0]['evidence']['reference_source'], 'USER_CSV_UNVERIFIED')
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        for value in ('UNKNOWN', None, 'ALL', 'REAL\x00'):
            with self.assertRaises(ValueError): reopened.recent(value)

    def test_conflicts_rejected_atomically_and_corruption_not_returned(self):
        first = report(); self.history.record_research(first, self.now)
        bad = copy.deepcopy(first); bad['early_research']['records'][0]['evidence']['reference_close_claim'] = '999'
        with self.assertRaises(ValueError): self.history.record_research(bad, self.now)
        self.assertEqual(len(self.history.recent('DEMO')), 1)
        for key, value in (('market_type_claim','OTC'), ('account_context','UNKNOWN'), ('signal','CALL')):
            bad = copy.deepcopy(first); bad[key] = value
            with self.assertRaises(ValueError): self.history.record_research(bad, self.now)
        with sqlite3.connect(self.path) as db: db.execute("UPDATE early_hypotheses SET payload = '{}' ")
        with self.assertRaises(ValueError): self.history.recent('DEMO')

    def test_lifecycle_is_transactional_immutable_and_survives_restart(self):
        first = report(50); self.history.record_research(first, self.now)
        self.assertEqual(self.history.recent('DEMO')[0]['lifecycle']['status'], 'UNRESOLVED')
        later = report(60); self.history.record_research(later, self.now)
        reopened = EarlyResearchHistory(self.path)
        life = reopened.recent('DEMO')[0]['lifecycle']
        self.assertEqual([e['state'] for e in life['events']], ['CREATED','EXPIRED'])
        reopened.record_research(first, self.now)  # shorter reimport does not undo an event
        self.assertEqual(reopened.recent('DEMO')[0]['lifecycle'], life)
        changed = analyze_research_csv(dataset(60, reverse_at=50), 'EUR/USD', 'NORMAL', 60,
                                       '2026-01-02T00:00:00Z', account_context='DEMO')
        changed['account_context'] = 'DEMO'
        with self.assertRaisesRegex(ValueError, 'conflicting early terminal'):
            reopened.record_research(changed, self.now)
        self.assertEqual(reopened.recent('DEMO')[0]['lifecycle'], life)
        self.assertEqual(reopened.recent('REAL'), [])

    def test_v1_migration_preserves_payload_without_inventing_events_and_rolls_back_corruption(self):
        self.history.record_research(report(), self.now)
        with sqlite3.connect(self.path) as db:
            before = db.execute('SELECT id,account,recorded_at,payload,checksum FROM early_hypotheses').fetchall()
            db.execute('DROP TABLE early_events'); db.execute('PRAGMA user_version=1')
        restored = EarlyResearchHistory(self.path)
        self.assertEqual(restored.recent('DEMO')[0]['lifecycle']['status'], 'UNRESOLVED')
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute('SELECT id,account,recorded_at,payload,checksum FROM early_hypotheses').fetchall(), before)
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 2)
            db.execute('DROP TABLE early_events'); db.execute('PRAGMA user_version=1')
            db.execute("UPDATE early_hypotheses SET payload='corrupt'")
        with self.assertRaises(ValueError): EarlyResearchHistory(self.path)
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT name FROM sqlite_master WHERE name='early_events'").fetchall(), [])

    def test_forged_otc_migration_rejected_and_original_preserved(self):
        import hashlib, json
        self.history.record_research(report(), self.now)
        with sqlite3.connect(self.path) as db:
            payload = json.loads(db.execute('SELECT payload FROM early_hypotheses').fetchone()[0])
            payload['market_type_claim'] = 'OTC'
            encoded = json.dumps(payload, sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False)
            db.execute('UPDATE early_hypotheses SET payload=?, checksum=?', (encoded, hashlib.sha256(encoded.encode('ascii')).hexdigest()))
            db.execute('DROP TABLE early_events'); db.execute('PRAGMA user_version=1')
        with self.assertRaises(ValueError): EarlyResearchHistory(self.path)
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 1)
            self.assertEqual(db.execute('SELECT payload FROM early_hypotheses').fetchone()[0], encoded)
            self.assertEqual(db.execute("SELECT name FROM sqlite_master WHERE name='early_events'").fetchall(), [])

    def test_concurrent_duplicate_and_invalid_schema(self):
        data = report(); errors = []
        def write():
            try: self.history.record_research(data, self.now)
            except Exception as exc: errors.append(exc)
        threads = [threading.Thread(target=write) for _ in range(4)]
        for thread in threads: thread.start()
        for thread in threads: thread.join(5)
        self.assertFalse(any(thread.is_alive() for thread in threads)); self.assertEqual(errors, [])
        self.assertEqual(len(self.history.recent('DEMO')), 1)
        with sqlite3.connect(self.path) as db: db.execute('CREATE TABLE injected (x TEXT)')
        with self.assertRaises(ValueError): EarlyResearchHistory(self.path)


if __name__ == '__main__': unittest.main()
