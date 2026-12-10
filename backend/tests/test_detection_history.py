import datetime as dt
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from detection_history import DetectionHistory, MAX_AGE, MAX_RECORDS
from local_bridge import State


def event(now, asset='EUR/USD', kind='NORMAL'):
    return {'timestamp': dt.datetime.fromtimestamp(now, dt.timezone.utc).isoformat(),
            'asset': asset, 'market_type': kind, 'status': 'DETECTED',
            'source': 'ACCESSIBILITY', 'confidence': .75, 'quotex_foreground': True}


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'history.sqlite3'

    def test_private_opt_in_persists_only_changes_and_no_signals(self):
        history = DetectionHistory(self.path)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        state = State(history)
        now = time.time()
        state.update(event(now), now)
        state.update(event(now + 1), now + 1)
        state.update(event(now + 2, 'GBP/USD'), now + 2)
        self.assertEqual(state.status(now + 2)['signal'], 'WAIT')
        records = DetectionHistory(self.path).recent()
        self.assertEqual([x['asset'] for x in records], ['GBP/USD', 'EUR/USD'])
        self.assertTrue(all(x['status'] == 'UNVERIFIED' for x in records))
        with sqlite3.connect(self.path) as db:
            self.assertEqual([r[1] for r in db.execute('PRAGMA table_info(observations)')],
                             ['id', 'observed_at', 'asset', 'market_type'])

    def test_retention_and_unknown_states(self):
        history = DetectionHistory(self.path)
        now = time.time()
        history.record(now - MAX_AGE - 1, 'EUR/USD', 'NORMAL', now - MAX_AGE - 1)
        history.record(now, '', 'UNKNOWN', now)
        self.assertEqual(len(history.recent()), 1)
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM observations').fetchone()[0], 1)
        with patch('detection_history.MAX_RECORDS', 2):
            for i in range(3):
                history.record(now + i, 'EUR/USD', 'NORMAL', now)
        self.assertEqual(len(history.recent()), 2)

    def test_insecure_directory_symlink_and_newer_schema_rejected(self):
        os.chmod(self.tmp.name, 0o755)
        with self.assertRaises(ValueError): DetectionHistory(self.path)
        os.chmod(self.tmp.name, 0o700)
        target = Path(self.tmp.name) / 'target'
        target.write_text('untouched')
        self.path.symlink_to(target)
        with self.assertRaises(OSError): DetectionHistory(self.path)
        self.assertEqual(target.read_text(), 'untouched')
        self.path.unlink()
        with sqlite3.connect(self.path) as db:
            db.execute('PRAGMA user_version = 2')
        os.chmod(self.path, 0o600)
        with self.assertRaises(ValueError): DetectionHistory(self.path)

    def test_refuses_to_migrate_unrelated_existing_database(self):
        with sqlite3.connect(self.path) as db:
            db.execute('CREATE TABLE user_data(value TEXT)')
            db.execute("INSERT INTO user_data VALUES ('keep me')")
        os.chmod(self.path, 0o600)
        with self.assertRaises(ValueError): DetectionHistory(self.path)
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute('SELECT value FROM user_data').fetchone()[0], 'keep me')

    def test_database_error_does_not_generate_signal(self):
        history = DetectionHistory(self.path)
        state = State(history)
        with patch.object(history, 'record', side_effect=sqlite3.OperationalError('secret')):
            status = state.update(event(time.time()))
        self.assertEqual(status['history_status'], 'ERROR')
        self.assertEqual(status['signal'], 'WAIT')
        self.assertNotIn('secret', str(status))


if __name__ == '__main__':
    unittest.main()
