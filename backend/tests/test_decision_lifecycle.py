"""WAIT observation lifecycle; fixtures are synthetic and never live signals."""
import datetime as dt
import os
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch

from backend.decision_lifecycle import WaitDecisionLifecycle
from backend.detection_history import WaitDecisionHistory
from backend.local_bridge import State, TTL


def event(now, asset='EUR/USD', kind='NORMAL'):
    return {'timestamp':dt.datetime.fromtimestamp(now, dt.timezone.utc).isoformat(), 'asset':asset,
            'market_type':kind, 'status':'DETECTED', 'source':'ACCESSIBILITY', 'confidence':0.8,
            'quotex_foreground':True}


class DecisionLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'wait.sqlite3'
        self.history = WaitDecisionHistory(self.path)
        self.state = State(decision_history=self.history)
        self.now = float(int(time.time()))

    def test_revision_switch_and_duplicate_reads_persist_once(self):
        self.assertEqual(self.state.status(self.now)['decision_lifecycle']['reason'], 'NO_OBSERVATION')
        first = self.state.update(event(self.now), self.now)
        first_id = first['decision_lifecycle']['decision_id']
        for _ in range(3):
            self.assertEqual(self.state.status(self.now)['decision_lifecycle']['decision_id'], first_id)
        self.assertEqual(len(self.history.recent()), 1)
        second = self.state.update(event(self.now + 1), self.now + 1)
        self.assertNotEqual(first_id, second['decision_lifecycle']['decision_id'])
        third = self.state.update(event(self.now + 2, 'GBP/USD', 'OTC'), self.now + 2)
        self.assertEqual(third['signal'], 'WAIT')
        rows = self.history.recent()
        self.assertEqual([r['state'] for r in rows], ['WAIT','INVALIDATED','WAIT','INVALIDATED','WAIT'])
        self.assertEqual(rows[1]['reason'], 'MARKET_CHANGED')
        self.assertEqual(rows[3]['reason'], 'REVISION_CHANGED')
        self.assertTrue(all(r['state'] in ('WAIT','INVALIDATED','EXPIRED') for r in rows))

    def test_expiry_and_clock_rollback_are_terminal_until_new_revision(self):
        created = self.state.update(event(self.now), self.now)['decision_lifecycle']
        self.assertEqual(self.state.status(self.now + TTL)['decision_lifecycle']['state'], 'WAIT')
        expired = self.state.status(self.now + TTL + 1)['decision_lifecycle']
        self.assertEqual(expired['state'], 'EXPIRED')
        self.assertEqual(expired['decision_id'], created['decision_id'])
        self.assertEqual(self.state.status(self.now + TTL + 2)['signal'], 'WAIT')
        self.assertEqual([r['state'] for r in self.history.recent()], ['EXPIRED','WAIT'])
        fresh = self.state.update(event(self.now + TTL + 3), self.now + TTL + 3)
        self.assertNotEqual(fresh['decision_lifecycle']['decision_id'], created['decision_id'])
        rollback = self.state.status(self.now + TTL + 2)['decision_lifecycle']
        self.assertEqual(rollback['state'], 'INVALIDATED')
        self.assertEqual(rollback['reason'], 'CLOCK_CHANGED')

    def test_expired_or_rolled_back_identity_cannot_reappear_without_new_revision(self):
        self.state.update(event(self.now), self.now)
        self.assertEqual(self.state.status(self.now + TTL + 1)['detection']['status'], 'STALE')
        again = self.state.status(self.now + 1)
        self.assertEqual((again['detection']['asset'], again['detection']['status']), ('', 'STALE'))
        self.assertIsNone(next(g for g in again['gate_evaluation']['gates'] if g['id'] == 'PAIR_VERIFIED')['provenance'])
        # An equal-time replay remains stale even if the system clock rolls back.
        replay = self.state.update(event(self.now), self.now + 1)
        self.assertEqual((replay['detection']['asset'], replay['detection']['status']), ('', 'STALE'))
        fresh = self.state.update(event(self.now + 2), self.now + 2)
        self.assertEqual(fresh['detection']['status'], 'UNVERIFIED')
        self.assertEqual(fresh['signal'], 'WAIT')

    def test_rollback_after_later_read_invalidates_same_revision_once(self):
        first = self.state.update(event(self.now), self.now)['decision_lifecycle']
        self.assertEqual(self.state.status(self.now + 5)['decision_lifecycle']['state'], 'WAIT')
        rollback_status = self.state.status(self.now + 3)
        self.assertEqual(rollback_status['detection']['status'], 'STALE')
        rolled = rollback_status['decision_lifecycle']
        self.assertEqual((rolled['decision_id'], rolled['state'], rolled['reason']),
                         (first['decision_id'], 'INVALIDATED', 'CLOCK_CHANGED'))
        self.assertEqual(self.state.status(self.now + 6)['decision_lifecycle']['state'], 'INVALIDATED')
        self.assertEqual([r['state'] for r in self.history.recent()], ['INVALIDATED', 'WAIT'])
        fresh = self.state.update(event(self.now + 7), self.now + 7)['decision_lifecycle']
        self.assertEqual(fresh['state'], 'WAIT')
        self.assertNotEqual(fresh['decision_id'], first['decision_id'])

    def test_unverified_replay_never_becomes_signal(self):
        self.state.update(event(self.now), self.now)
        result = self.state.update(event(self.now), self.now)
        self.assertEqual(result['gate_evaluation']['provenance_status'], 'REPLAYED_OR_OUT_OF_ORDER_CLAIM')
        self.assertEqual(result['decision_lifecycle']['reason'], 'EVIDENCE_UNAVAILABLE')
        self.assertEqual(result['signal'], 'WAIT')
        self.assertTrue(all(g['status'] == 'UNKNOWN' for g in result['gate_evaluation']['gates']))

    def test_history_failure_is_latched_and_wait_only(self):
        with patch.object(self.history, 'record_decision', side_effect=sqlite3.OperationalError('sensitive')):
            status = self.state.update(event(self.now), self.now)
        self.assertEqual(status['decision_history_status'], 'ERROR')
        self.assertNotIn('sensitive', str(status)); self.assertEqual(status['signal'], 'WAIT')
        self.assertEqual(self.state.update(event(self.now + 1), self.now + 1)['decision_history_status'], 'ERROR')

    def test_invalid_lifecycle_revision_cannot_restore_previous_work(self):
        life = WaitDecisionLifecycle(15)
        args = dict(now=100, generation=1, revision=2, asset='EUR/USD', market_type='NORMAL',
                    claimed_at=100, provenance_status='CLIENT_CLAIM')
        value = life.update(**args)
        with self.assertRaises(ValueError): life.update(**{**args, 'revision':1})
        same = life.update(**{**args, 'asset':'GBP/USD'})
        self.assertEqual(same['state'], 'INVALIDATED')
        self.assertEqual(same['decision_id'], value['decision_id'])
        self.assertEqual(life.update(**args)['state'], 'INVALIDATED')

    def test_retention_removes_complete_decisions_without_orphaning_transitions(self):
        with patch('backend.detection_history.MAX_RECORDS', 4):
            first = self.state.update(event(self.now), self.now)['decision_lifecycle']['decision_id']
            second = self.state.update(event(self.now + 1), self.now + 1)['decision_lifecycle']['decision_id']
            third = self.state.update(event(self.now + 2), self.now + 2)['decision_lifecycle']['decision_id']
            rows = self.history.recent()
        self.assertNotIn(first, [r['decision_id'] for r in rows])
        self.assertEqual([r['state'] for r in rows if r['decision_id'] == second], ['INVALIDATED', 'WAIT'])
        self.assertEqual([r['state'] for r in rows if r['decision_id'] == third], ['WAIT'])
        self.assertLessEqual(len(rows), 4)

    def test_age_retention_uses_latest_transition_for_the_whole_decision(self):
        with patch('backend.detection_history.MAX_AGE', 10):
            first = self.state.update(event(self.now), self.now)['decision_lifecycle']['decision_id']
            self.state.update(event(self.now + 9), self.now + 9)
            # The first WAIT is old at +11, but its invalidation is still recent.
            self.state.update(event(self.now + 11), self.now + 11)
            self.assertEqual([r['state'] for r in self.history.recent() if r['decision_id'] == first],
                             ['INVALIDATED', 'WAIT'])
            self.state.update(event(self.now + 20), self.now + 20)
            self.assertNotIn(first, [r['decision_id'] for r in self.history.recent()])

    def test_database_permissions_transition_integrity_and_no_outcomes(self):
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.state.update(event(self.now), self.now)
        row = self.history.recent()[0]
        with self.assertRaises(ValueError): self.history.record_decision(row, row['at'])
        bad = {**row, 'state':'EXPIRED', 'reason':'EVIDENCE_EXPIRED', 'at':self.now + 1}
        with self.assertRaises(ValueError): self.history.record_decision(bad, bad['at'])
        bad = {**row, 'state':'CALL', 'reason':'UNVERIFIED_EVIDENCE'}
        with self.assertRaises(ValueError): self.history.record_decision(bad, bad['at'])
        changed = {**row, 'state':'INVALIDATED', 'reason':'MARKET_CHANGED', 'asset':'GBP/USD', 'at':self.now + 1}
        with self.assertRaises(ValueError): self.history.record_decision(changed, changed['at'])
        terminal = {**row, 'state':'INVALIDATED', 'reason':'REVISION_CHANGED', 'at':self.now + 1}
        self.history.record_decision(terminal, terminal['at'])
        expired = {**row, 'state':'EXPIRED', 'reason':'EVIDENCE_EXPIRED', 'at':self.now + TTL + 1}
        with self.assertRaises(ValueError): self.history.record_decision(expired, expired['at'])
        with sqlite3.connect(self.path) as db:
            names = [r[1] for r in db.execute('PRAGMA table_info(wait_events)')]
        self.assertNotIn('outcome', names); self.assertNotIn('price', names)
        self.assertEqual(len(WaitDecisionHistory(self.path).recent()), 2)
        os.chmod(self.tmp.name, 0o755)
        with self.assertRaises(ValueError): WaitDecisionHistory(self.path)
        os.chmod(self.tmp.name, 0o700)

if __name__ == '__main__': unittest.main()
