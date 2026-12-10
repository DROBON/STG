"""Synthetic opt-in diagnostic records, never live candles or broker evidence."""
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from backend.detection_history import ScreenDiagnosticHistory
from backend.history_backup import snapshot
from backend.local_bridge import State
from backend.tests.test_live_geometry_integration import event, lease, frame


class ScreenDiagnosticHistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name); self.path = self.root / 'screen.db'
        self.history = ScreenDiagnosticHistory(self.path)
        self.now = int(time.time())

    def test_opt_in_frames_dedup_and_unknown_partition_no_prices(self):
        state = State(screen_history=self.history); state.update(event(self.now), self.now)
        token = lease(state, self.now)
        estimate = {'open':'1.125','high':'1.200','low':'1.000','close':'1.175'}
        for i in range(2, 7):
            state.screen_frame(frame(token, i, self.now + i, estimate=estimate), self.now + i)
        rows = self.history.recent()
        self.assertEqual([r['reason'] for r in rows], ['CONSECUTIVE_CLIENT_CLAIMS', 'FIRST_DELIVERED_FRAME'])
        self.assertTrue(all(r['account_context'] == 'UNKNOWN' and r['market_type_claim'] == 'NORMAL' and
                            r['classification'] == 'UNVERIFIED_DIAGNOSTIC' and r['decision'] == 'BLOCK' for r in rows))
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        with sqlite3.connect(self.path) as db:
            contents = str(db.execute('SELECT * FROM screen_events').fetchall())
        self.assertNotIn('1.125', contents); self.assertNotIn('12345678', contents)
        self.assertEqual(state.status(self.now + 6)['screen_history_status'], 'ENABLED')
        self.assertEqual(state.status(self.now + 6)['signal'], 'WAIT')
        state.update(event(self.now + 7, market='OTC'), self.now + 7)
        self.assertEqual(self.history.recent()[0]['reason'], 'MARKET_REVISION_CHANGED')
        with self.assertRaises(ValueError): lease(state, self.now + 7)
        self.assertTrue(all(r['market_type_claim'] == 'NORMAL' for r in self.history.recent()))

    def test_duplicate_restart_backup_restore_and_interrupted_publication(self):
        self.assertTrue(self.history.record(self.now, 'EUR/USD', 'NORMAL', 'UNANCHORED', 'FIRST_DELIVERED_FRAME'))
        reopened = ScreenDiagnosticHistory(self.path)
        self.assertFalse(reopened.record(self.now + 1, 'EUR/USD', 'NORMAL', 'UNANCHORED', 'FIRST_DELIVERED_FRAME'))
        backup, restore = self.root/'backup', self.root/'restore'
        snapshot('screen-diagnostics', self.path, backup); snapshot('screen-diagnostics', backup, restore)
        self.assertEqual(ScreenDiagnosticHistory(restore).recent(), self.history.recent())
        with patch('backend.history_backup.os.link', side_effect=OSError('interrupted')):
            with self.assertRaises(OSError): snapshot('screen-diagnostics', self.path, self.root/'interrupted')
        self.assertFalse((self.root/'interrupted').exists()); self.assertEqual(len(self.history.recent()), 1)
        self.assertEqual(list(self.root.glob('.stg-history-*.tmp')), [])

    def test_write_failure_is_visible_but_never_enables_signal(self):
        state = State(screen_history=self.history); state.update(event(self.now), self.now); token = lease(state, self.now)
        with patch.object(self.history, 'record', side_effect=sqlite3.OperationalError('private secret')):
            result = state.screen_frame(frame(token, 2, self.now + 2), self.now + 2)
        self.assertEqual(result['screen_history_status'], 'ERROR'); self.assertEqual(result['signal'], 'WAIT')
        self.assertNotIn('private secret', str(result)); self.assertEqual(self.history.recent(), [])

    def test_parallel_duplicate_transition_is_atomic(self):
        barrier = threading.Barrier(8); results = []; errors = []
        def worker():
            try:
                barrier.wait(); results.append(self.history.record(self.now, 'EUR/USD', 'NORMAL', 'UNANCHORED', 'FIRST_DELIVERED_FRAME'))
            except Exception as exc: errors.append(exc)
        threads = [threading.Thread(target=worker) for _ in range(8)]
        for thread in threads: thread.start()
        for thread in threads: thread.join(3); self.assertFalse(thread.is_alive())
        self.assertEqual(errors, []); self.assertEqual(sum(results), 1); self.assertEqual(len(self.history.recent()), 1)

    def test_interrupted_transaction_leaves_previous_transition_intact(self):
        self.history.record(self.now, 'EUR/USD','NORMAL','UNKNOWN','NO_ASSOCIATION_CLAIM')
        with sqlite3.connect(self.path) as db:
            db.execute("CREATE TRIGGER fail_transition BEFORE INSERT ON screen_events BEGIN SELECT RAISE(ABORT, 'interrupted'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.history.record(self.now+1, 'EUR/USD','NORMAL','UNAVAILABLE','FRAME_STALE')
        with sqlite3.connect(self.path) as db:
            rows = db.execute('SELECT state,reason FROM screen_events').fetchall()
            db.execute('DROP TRIGGER fail_transition')
        self.assertEqual(rows, [('UNKNOWN','NO_ASSOCIATION_CLAIM')])
        reopened = ScreenDiagnosticHistory(self.path)
        self.assertTrue(reopened.record(self.now+2, 'EUR/USD','NORMAL','UNAVAILABLE','FRAME_STALE'))
        self.assertEqual(len(reopened.recent()), 2)

    def test_schema_scoping_and_out_of_order_rejected(self):
        for args in [(self.now,'EUR/USD','OTC','UNKNOWN','NO_ASSOCIATION_CLAIM'),
                     (self.now,'EUR/USD','NORMAL','VERIFIED','FIRST_DELIVERED_FRAME'),
                     (self.now,'EUR/USD','NORMAL','UNANCHORED','CLOSED')]:
            with self.assertRaises(ValueError): self.history.record(*args)
        self.history.record(self.now, 'EUR/USD','NORMAL','UNKNOWN','NO_ASSOCIATION_CLAIM')
        with self.assertRaises(ValueError): self.history.record(self.now-1, 'EUR/USD','NORMAL','UNAVAILABLE','FRAME_STALE')
        with sqlite3.connect(self.path) as db: db.execute("UPDATE screen_events SET account_context='REAL'")
        with self.assertRaises(ValueError): self.history.recent()
        other = self.root/'other'; other.write_text('private'); other.chmod(0o600)
        self.assertEqual(other.read_text(), 'private')

    def test_opt_out_does_not_create_screen_database(self):
        self.path.unlink()
        state = State(); state.update(event(self.now), self.now); token = lease(state, self.now)
        state.screen_frame(frame(token, 2, self.now+2), self.now+2)
        self.assertFalse(self.path.exists()); self.assertEqual(state.status(self.now+2)['screen_history_status'], 'DISABLED')


if __name__ == '__main__': unittest.main()
