"""Synthetic research-only outcome history, never broker or device evidence."""
import copy
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from backend.detection_history import ResearchOutcomeHistory
from backend.tests.test_dual_market_research import dataset, run


class ResearchOutcomeHistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'outcomes.sqlite3'
        self.history = ResearchOutcomeHistory(self.path)
        self.now = time.time()
        self.report = run(dataset(50), 'OTC')

    def test_only_hypothetical_stored_with_provenance_and_no_csv(self):
        self.assertEqual(self.history.record_research(self.report, self.now), {'inserted': 2, 'existing': 0})
        self.assertEqual(self.history.record_research(self.report, self.now), {'inserted': 0, 'existing': 2})
        rows = self.history.recent()
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(r['classification'] == 'HYPOTHETICAL_BACKTEST' and not r['broker_outcome'] and
                            r['verification'] == 'NOT_AUTHENTICATED' and r['market_type_claim'] == 'OTC' for r in rows))
        for kind in ('VERIFIED_BROKER_OUTCOME', 'UNVERIFIED_OBSERVATION', 'UNKNOWN_OUTCOME'):
            self.assertEqual(self.history.recent(category=kind), [])
        with self.assertRaises(ValueError): self.history.recent(category='VERIFIED')
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        with sqlite3.connect(self.path) as db:
            fields = {r[1] for r in db.execute('PRAGMA table_info(research_outcomes)')}
            self.assertFalse({'price','csv','screenshot','signal','account'} & fields)
        self.assertEqual(len(ResearchOutcomeHistory(self.path).recent()), 2)

    def test_duplicates_are_idempotent_under_concurrency_and_markets_separate(self):
        errors = []
        def insert():
            try: self.history.record_research(self.report, self.now)
            except Exception as exc: errors.append(exc)
        threads = [threading.Thread(target=insert) for _ in range(8)]
        for t in threads: t.start()
        for t in threads: t.join(5)
        self.assertTrue(all(not t.is_alive() for t in threads)); self.assertEqual(errors, [])
        self.assertEqual(len(self.history.recent()), 2)
        self.history.record_research(run(dataset(50, kind='NORMAL'), 'NORMAL'), self.now)
        self.assertEqual({r['market_type_claim'] for r in self.history.recent()}, {'NORMAL','OTC'})

    def test_account_claims_are_isolated_and_legacy_is_unknown(self):
        real_report = run(dataset(50, kind='NORMAL'), 'NORMAL')
        self.history.record_research(real_report, self.now)  # old/no account is UNKNOWN
        self.history.record_research({**real_report, 'account_context':'DEMO'}, self.now)
        self.history.record_research({**real_report, 'account_context':'REAL'}, self.now)
        self.assertEqual(len(self.history.recent()), 2)  # default cannot combine account partitions
        with self.assertRaises(ValueError): self.history.recent(account_context=None)
        with self.assertRaises(ValueError): self.history.recent(account_context='ALL')
        for account in ('UNKNOWN', 'DEMO', 'REAL'):
            rows = self.history.recent(account_context=account)
            self.assertEqual(len(rows), 2)
            self.assertTrue(all(r['account_context'] == account and not r['broker_outcome'] for r in rows))
        with self.assertRaises(ValueError): self.history.recent(account_context='invalid')
        with self.assertRaises(ValueError): self.history.record_research({**self.report, 'account_context':'REAL'}, self.now)
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE research_outcomes SET account_context = 'REAL' WHERE account_context = 'DEMO'")
        with self.assertRaises(ValueError): self.history.recent(account_context='REAL')

    def test_concurrent_account_writes_keep_duplicate_protection_separate(self):
        report = run(dataset(50, kind='NORMAL'), 'NORMAL')
        errors = []
        def insert(account):
            try: self.history.record_research({**report, 'account_context':account}, self.now)
            except Exception as exc: errors.append(exc)
        threads = [threading.Thread(target=insert, args=(account,)) for account in ('REAL','DEMO','REAL','DEMO')]
        for thread in threads: thread.start()
        for thread in threads: thread.join(5)
        self.assertFalse(any(thread.is_alive() for thread in threads))
        self.assertEqual(errors, [])
        self.assertEqual(len(self.history.recent(account_context='DEMO')), 2)
        self.assertEqual(len(self.history.recent(account_context='REAL')), 2)
        self.assertEqual(self.history.recent(account_context='UNKNOWN'), [])

    def test_original_v1_migration_preserves_unknown_records_and_checksum(self):
        self.history.record_research(self.report, self.now)
        with sqlite3.connect(self.path) as db:
            db.execute('ALTER TABLE research_outcomes DROP COLUMN account_context')
            db.execute('PRAGMA user_version = 1')
        reopened = ResearchOutcomeHistory(self.path)
        self.assertEqual(len(reopened.recent(account_context='UNKNOWN')), 2)
        self.assertEqual(reopened.recent(account_context='DEMO'), [])
        self.assertEqual(reopened.recent(account_context='REAL'), [])
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 2)

    def test_forged_or_invalid_report_and_inconsistent_counts_are_rejected_atomically(self):
        for key, value in (('signal', 'CALL'), ('source_status', 'VERIFIED'), ('research_only', False),
                           ('input_utf8_sha256', 'x'), ('market_type_claim', 'NORMAL'), ('timeframe_seconds', True)):
            with self.subTest(key=key):
                bad = copy.deepcopy(self.report); bad[key] = value
                with self.assertRaises(ValueError): self.history.record_research(bad, self.now)
        bad = copy.deepcopy(self.report)
        bad['candle_walk_forward']['folds'][1]['test_hypothetical']['correct'] += 1
        with self.assertRaises(ValueError): self.history.record_research(bad, self.now)
        self.assertEqual(self.history.recent(), [])
        for now in (float('nan'), -1, True):
            with self.assertRaises(ValueError): self.history.record_research(self.report, now)

    def test_clock_rollback_does_not_return_future_records(self):
        self.history.record_research(self.report, self.now)
        with patch('backend.detection_history.time.time', return_value=self.now - 1):
            with self.assertRaises(ValueError): self.history.recent()
        self.assertEqual(len(self.history.recent()), 2)

    def test_tampered_row_is_not_returned_as_a_valid_outcome(self):
        self.history.record_research(self.report, self.now)
        with sqlite3.connect(self.path) as db:
            db.execute('UPDATE research_outcomes SET correct = correct + 1 WHERE id = 1')
        with self.assertRaises(ValueError): self.history.recent()

    def test_retention_and_no_unsupported_schema(self):
        with patch('backend.detection_history.MAX_RECORDS', 1):
            self.history.record_research(self.report, self.now)
            self.assertEqual(len(self.history.recent()), 1)
        with sqlite3.connect(self.path) as db: db.execute('CREATE TABLE injected (a TEXT)')
        with self.assertRaises(ValueError): ResearchOutcomeHistory(self.path)


if __name__ == '__main__': unittest.main()
