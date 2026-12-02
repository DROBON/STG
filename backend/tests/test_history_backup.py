"""Local synthetic SQLite snapshots; no broker or device claims."""
from pathlib import Path
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from backend.detection_history import DetectionHistory, WaitDecisionHistory, ResearchOutcomeHistory, EarlyResearchHistory
from backend.history_backup import snapshot
from backend.tests.test_dual_market_research import dataset, run


class HistoryBackupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_snapshot_restore_and_account_separation(self):
        source, backup, restored = (self.root / n for n in ('source.db', 'backup.db', 'restored.db'))
        history = ResearchOutcomeHistory(source)
        report = run(dataset(50, kind='NORMAL'), 'NORMAL')
        for account in ('DEMO', 'REAL'):
            history.record_research({**report, 'account_context': account}, time.time())
        snapshot('research', source, backup)
        snapshot('research', backup, restored)
        result = ResearchOutcomeHistory(restored)
        for account in ('DEMO', 'REAL'):
            self.assertEqual(len(result.recent(account_context=account)), 2)
            self.assertTrue(all(r['account_context'] == account for r in result.recent(account_context=account)))
        self.assertEqual(result.recent(account_context='UNKNOWN'), [])
        self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
        self.assertEqual(restored.stat().st_mode & 0o777, 0o600)

    def test_early_hypothesis_backup_restore_preserves_partition(self):
        from backend.tests.test_early_history import report
        source, backup, restored = (self.root / n for n in ('early.db','early-copy.db','early-restored.db'))
        h = EarlyResearchHistory(source)
        h.record_research(report(account='DEMO'), time.time())
        h.record_research(report(account='REAL'), time.time())
        snapshot('early', source, backup); snapshot('early', backup, restored)
        restored_history = EarlyResearchHistory(restored)
        for account in ('DEMO','REAL'):
            records = restored_history.recent(account)
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0]['account_context_claim'], account)

    def test_legacy_early_snapshot_remains_v1_and_can_migrate_after_restore(self):
        from backend.tests.test_early_history import report
        source, backup = self.root / 'early-v1', self.root / 'early-v1-copy'
        EarlyResearchHistory(source).record_research(report(), time.time())
        with sqlite3.connect(source) as db:
            db.execute('DROP TABLE early_events'); db.execute('PRAGMA user_version=1')
        snapshot('early', source, backup)
        with sqlite3.connect(source) as db: self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 1)
        with sqlite3.connect(backup) as db: self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 1)
        migrated = EarlyResearchHistory(backup)
        self.assertEqual(migrated.recent('DEMO')[0]['lifecycle']['status'], 'UNRESOLVED')

    def test_wrong_kind_corrupt_private_permissions_and_existing_destination(self):
        source, dest = self.root / 'source', self.root / 'destination'
        DetectionHistory(source)
        with self.assertRaises(ValueError): snapshot('research', source, dest)
        self.assertFalse(dest.exists())
        dest.write_bytes(b'do not overwrite'); dest.chmod(0o600)
        with self.assertRaises(ValueError): snapshot('detections', source, dest)
        self.assertEqual(dest.read_bytes(), b'do not overwrite')
        source.chmod(0o644)
        with self.assertRaises(ValueError): snapshot('detections', source, self.root / 'bad')
        source.chmod(0o600)
        link = self.root / 'link'; link.symlink_to(source)
        with self.assertRaises(ValueError): snapshot('detections', link, self.root / 'bad')
        corrupt = self.root / 'corrupt'; corrupt.write_bytes(b'not a database'); corrupt.chmod(0o600)
        with self.assertRaises(sqlite3.DatabaseError): snapshot('detections', corrupt, self.root / 'bad')
        self.assertFalse((self.root / 'bad').exists())
        self.assertEqual(list(self.root.glob('.stg-history-*.tmp')), [])

    def test_wal_included_and_interrupted_publication_preserves_original(self):
        source, backup = self.root / 'source', self.root / 'backup'
        DetectionHistory(source)
        with sqlite3.connect(source) as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute("INSERT INTO observations(observed_at,asset,market_type) VALUES (?, 'EUR/USD', 'NORMAL')", (time.time(),))
            db.commit()
            snapshot('detections', source, backup)
            self.assertEqual(len(DetectionHistory(backup).recent()), 1)
            with patch('backend.history_backup.os.link', side_effect=OSError('simulated interruption')):
                with self.assertRaises(OSError): snapshot('detections', source, self.root / 'interrupted')
            self.assertFalse((self.root / 'interrupted').exists())
            self.assertEqual(len(DetectionHistory(source).recent()), 1)
        self.assertEqual(list(self.root.glob('.stg-history-*.tmp')), [])

    def test_timeout_does_not_publish_partial_snapshot(self):
        source, target = self.root / 'source', self.root / 'target'
        DetectionHistory(source)
        with patch('backend.history_backup.time.monotonic', side_effect=[0, 11]):
            with self.assertRaises(TimeoutError): snapshot('detections', source, target)
        self.assertFalse(target.exists())
        self.assertEqual(list(self.root.glob('.stg-history-*.tmp')), [])
        self.assertEqual(DetectionHistory(source).recent(), [])

    def test_rejects_legacy_version_and_duplicate_race_without_changing_source(self):
        source, target = self.root / 'source', self.root / 'target'
        ResearchOutcomeHistory(source)
        with sqlite3.connect(source) as db:
            db.execute('ALTER TABLE research_outcomes DROP COLUMN account_context')
            db.execute('PRAGMA user_version=1')
        with self.assertRaisesRegex(ValueError, 'schema version'):
            snapshot('research', source, target)
        with sqlite3.connect(source) as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 1)
        self.assertFalse(target.exists())
        DetectionHistory(self.root / 'detection')
        def collision(src, dst, **kwargs):
            Path(dst).write_bytes(b'existing concurrent data')
            raise FileExistsError('destination appeared concurrently')
        with patch('backend.history_backup.os.link', side_effect=collision):
            with self.assertRaises(FileExistsError): snapshot('detections', self.root / 'detection', target)
        self.assertEqual(target.read_bytes(), b'existing concurrent data')
        self.assertEqual(list(self.root.glob('.stg-history-*.tmp')), [])

    def test_cli_and_empty_wait_history(self):
        source, backup = self.root / 'wait', self.root / 'backup'
        WaitDecisionHistory(source)
        result = subprocess.run([sys.executable, '-m', 'backend.history_backup', 'backup', '--kind', 'wait',
                                 '--source', str(source), '--destination', str(backup)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(WaitDecisionHistory(backup).recent(), [])
        again = subprocess.run([sys.executable, '-m', 'backend.history_backup', 'restore', '--kind', 'wait',
                                '--source', str(source), '--destination', str(backup)], capture_output=True, text=True)
        self.assertNotEqual(again.returncode, 0)
        self.assertIn('already exists', again.stderr)


if __name__ == '__main__': unittest.main()
