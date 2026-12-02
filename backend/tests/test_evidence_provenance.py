"""Synthetic trust-boundary tests; no broker/source verification is implied."""
import datetime as dt
import threading
import unittest
from backend.critical_gates import DUAL_GATE_IDS
from backend.evidence_provenance import LiveEvidenceLedger, PROVENANCE_LEVELS, validate_live_provenance
from backend.local_bridge import State


def record(ledger, claimed=100, acquired=100, revision=1, generation=1, asset='EUR/USD', kind='NORMAL'):
    ledger.record_client_claim(claimed_at=claimed, acquired_at=acquired, asset=asset, market_type=kind,
                               generation=generation, revision=revision)


def access_event(ts, pair='EUR/USD', kind='NORMAL'):
    return {'timestamp': dt.datetime.fromtimestamp(ts, dt.timezone.utc).isoformat(), 'asset': pair,
            'market_type': kind, 'source':'ACCESSIBILITY', 'status':'DETECTED',
            'quotex_foreground':True, 'confidence':0.7}


class ProvenanceTests(unittest.TestCase):
    def test_all_28_gates_block_and_only_unverified_source_metadata_is_issued(self):
        ledger = LiveEvidenceLedger(15); record(ledger)
        report = ledger.evaluate(now=100, generation=1, revision=1)
        self.assertEqual(report['decision'], 'WAIT')
        self.assertEqual([g['id'] for g in report['gates']], list(DUAL_GATE_IDS))
        self.assertEqual(len(report['blocking_gates']), 28)
        self.assertTrue(all(g['status'] == 'UNKNOWN' for g in report['gates']))
        found = [g for g in report['gates'] if g['provenance'] is not None]
        self.assertEqual({g['id'] for g in found}, {'PAIR_VERIFIED', 'MARKET_CLASSIFICATION'})
        for gate in found:
            p = gate['provenance']
            self.assertEqual(p['status'], 'CLIENT_CLAIM')
            self.assertEqual(p['source_identity'], 'LOCAL_CLIENT_UNVERIFIED')
            self.assertEqual(p['source_type'], 'ACCESSIBILITY_HEADER_CLAIM')
            self.assertEqual(p['integrity'], 'NOT_AUTHENTICATED')
            self.assertEqual(p['validation'], 'SCHEMA_CHECKED_UNVERIFIED')
            self.assertEqual(p['verification_method'], 'SCHEMA_ONLY_NO_SOURCE_VERIFICATION')
            self.assertEqual(p['claimed_observed_at'], 100)
            self.assertEqual(p['acquired_at'], 100)
            self.assertEqual(p['expires_at'], 115)
            self.assertEqual(p['market_type_claim'], 'NORMAL')
            self.assertIsNone(p['timeframe_seconds']); self.assertIsNone(p['frame_id'])
            self.assertEqual((p['generation'], p['revision']), (1, 1))
        self.assertEqual(PROVENANCE_LEVELS, {'CLIENT_CLAIM','SCREEN_ESTIMATED','LOCALLY_OBSERVED','SOURCE_AUTHENTICATED','VERIFIED'})
        found[0]['provenance']['status'] = 'VERIFIED'
        again = ledger.evaluate(now=100, generation=1, revision=1)
        self.assertTrue(all(g['provenance'] is None or g['provenance']['status'] == 'CLIENT_CLAIM' for g in again['gates']))

    def test_all_gate_provenance_paths_reject_forgery_mismatch_and_expiry(self):
        ledger = LiveEvidenceLedger(15); record(ledger)
        report = ledger.evaluate(now=100, generation=1, revision=1)
        p = next(g['provenance'] for g in report['gates'] if g['provenance'])
        context = dict(now=100, asset='EUR/USD', market_type='NORMAL', generation=1, revision=1)
        for gate_id in DUAL_GATE_IDS:
            with self.subTest(gate=gate_id):
                validation = validate_live_provenance(gate_id, p, **context)
                self.assertIn(validation, ('CLIENT_CLAIM_NOT_VERIFIED', 'FRAME_UNAVAILABLE', 'TIMEFRAME_UNAVAILABLE'))
                self.assertEqual(validate_live_provenance(gate_id, {**p, 'status':'VERIFIED'}, **context), 'UNSUPPORTED_OR_FORGED_SOURCE')
                self.assertEqual(validate_live_provenance(gate_id, {**p, 'status':'SOURCE_AUTHENTICATED'}, **context), 'UNSUPPORTED_OR_FORGED_SOURCE')
                self.assertEqual(validate_live_provenance(gate_id, {**p, 'integrity':'AUTHENTICATED'}, **context), 'UNSUPPORTED_OR_FORGED_SOURCE')
                self.assertEqual(validate_live_provenance(gate_id, {**p, 'frame_id':1}, **context), 'UNSUPPORTED_HEADER_CONTEXT')
                self.assertEqual(validate_live_provenance(gate_id, {**p, 'timeframe_seconds':60}, **context), 'UNSUPPORTED_HEADER_CONTEXT')
                self.assertEqual(validate_live_provenance(gate_id, p, **{**context, 'revision':2}), 'REVISION_MISMATCH')
                self.assertEqual(validate_live_provenance(gate_id, p, **{**context, 'generation':2}), 'REVISION_MISMATCH')
                self.assertEqual(validate_live_provenance(gate_id, p, **{**context, 'market_type':'OTC'}), 'MARKET_MISMATCH_OR_UNKNOWN')
                self.assertEqual(validate_live_provenance(gate_id, p, **{**context, 'asset':'GBP/USD'}), 'MARKET_MISMATCH_OR_UNKNOWN')
                self.assertEqual(validate_live_provenance(gate_id, p, **{**context, 'now':116}), 'STALE_OR_INVALID_ACQUISITION')
                self.assertEqual(validate_live_provenance(gate_id, p, **{**context, 'now':99}), 'STALE_OR_INVALID_ACQUISITION')
                self.assertEqual(validate_live_provenance(gate_id, {**p, 'acquired_at':float('nan')}, **context), 'STALE_OR_INVALID_ACQUISITION')
                self.assertEqual(validate_live_provenance(gate_id, {**p, 'extra':'verified'}, **context), 'MALFORMED_PROVENANCE')
                self.assertEqual(validate_live_provenance(gate_id, None, **context), 'EVIDENCE_UNAVAILABLE')
        with self.assertRaises(ValueError): validate_live_provenance('NOT_A_GATE', p, **context)
        self.assertTrue(all(g['status'] == 'UNKNOWN' and g['provenance_validation'] != 'PASS' for g in report['gates']))

    def test_replay_expiry_revision_and_clock_are_fail_closed(self):
        ledger = LiveEvidenceLedger(15); record(ledger)
        self.assertEqual(ledger.evaluate(now=115, generation=1, revision=1)['provenance_status'], 'CLIENT_CLAIM')
        self.assertEqual(ledger.evaluate(now=115.001, generation=1, revision=1)['provenance_status'], 'EVIDENCE_STALE_OR_CLOCK_CHANGED')
        self.assertEqual(ledger.evaluate(now=100, generation=1, revision=1)['provenance_status'], 'EVIDENCE_STALE_OR_CLOCK_CHANGED')
        other = LiveEvidenceLedger(15); record(other)
        self.assertEqual(other.evaluate(now=100, generation=2, revision=1)['provenance_status'], 'REVISION_CHANGED')
        self.assertEqual(other.evaluate(now=100, generation=1, revision=2)['provenance_status'], 'REVISION_CHANGED')
        self.assertEqual(other.evaluate(now=99, generation=1, revision=1)['provenance_status'], 'EVIDENCE_STALE_OR_CLOCK_CHANGED')
        self.assertEqual(other.evaluate(now=100, generation=1, revision=1)['provenance_status'], 'EVIDENCE_STALE_OR_CLOCK_CHANGED')
        record(ledger, claimed=100, acquired=101, revision=2)
        self.assertEqual(ledger.evaluate(now=101, generation=1, revision=2)['provenance_status'], 'REPLAYED_OR_OUT_OF_ORDER_CLAIM')
        record(ledger, claimed=102, acquired=102, revision=2)
        self.assertEqual(ledger.evaluate(now=102, generation=1, revision=2)['provenance_status'], 'REPLAYED_REVISION')
        record(ledger, claimed=103, acquired=102, revision=3)
        self.assertEqual(ledger.evaluate(now=102, generation=1, revision=3)['provenance_status'], 'STALE_OR_FUTURE_CLAIM')
        record(ledger, claimed=102, acquired=102, revision=4)
        self.assertEqual(ledger.evaluate(now=102, generation=1, revision=4)['provenance_status'], 'CLIENT_CLAIM')

    def test_mid_lifetime_clock_rollback_revokes_claim_until_new_revision(self):
        ledger = LiveEvidenceLedger(15); record(ledger)
        self.assertEqual(ledger.evaluate(now=105, generation=1, revision=1)['provenance_status'], 'CLIENT_CLAIM')
        self.assertEqual(ledger.evaluate(now=103, generation=1, revision=1)['provenance_status'], 'EVIDENCE_STALE_OR_CLOCK_CHANGED')
        report = ledger.evaluate(now=106, generation=1, revision=1)
        self.assertEqual(report['provenance_status'], 'EVIDENCE_STALE_OR_CLOCK_CHANGED')
        self.assertTrue(all(g['provenance'] is None for g in report['gates']))
        record(ledger, claimed=107, acquired=107, revision=2)
        self.assertEqual(ledger.evaluate(now=107, generation=1, revision=2)['provenance_status'], 'CLIENT_CLAIM')

    def test_invalid_claim_and_cross_market_are_not_promoted(self):
        ledger = LiveEvidenceLedger(15)
        for bad in (True, float('nan'), float('inf')):
            with self.assertRaises(ValueError): record(ledger, claimed=bad)
        with self.assertRaises(ValueError): record(ledger, asset='EUR/USD NORMAL', kind='NORMAL')
        with self.assertRaises(ValueError): record(ledger, asset='EUR/USD', kind='UNKNOWN')
        record(ledger, kind='OTC')
        report = ledger.evaluate(now=100, generation=1, revision=1)
        p = next(g['provenance'] for g in report['gates'] if g['provenance'])
        self.assertEqual(p['market_type_claim'], 'OTC')
        self.assertTrue(all(g['status'] == 'UNKNOWN' for g in report['gates']))
        record(ledger, claimed=101, acquired=101, revision=2, generation=2, asset='', kind='UNKNOWN')
        self.assertEqual(ledger.evaluate(now=101, generation=2, revision=2)['provenance_status'], 'MARKET_UNKNOWN')

    def test_state_serializes_current_revision_and_gate_snapshot(self):
        state = State(); base = 1700000000.0
        state.update(access_event(base), base)
        barrier = threading.Barrier(2); errors = []
        def writer():
            barrier.wait()
            for i in range(1, 100):
                state.update(access_event(base + i, 'EUR/USD' if i % 2 else 'GBP/USD'), base + i)
        def reader():
            barrier.wait()
            for _ in range(100):
                with state.lock:
                    snapshot = state._status(state.event['timestamp'])
                for gate in snapshot['gate_evaluation']['gates']:
                    p = gate['provenance']
                    if p is not None and (p['revision'] != snapshot['observation_revision'] or
                                          p['generation'] != snapshot['generation'] or
                                          p['asset_claim'] != snapshot['detection']['asset']):
                        errors.append((snapshot, p))
                lifecycle = snapshot['decision_lifecycle']
                if lifecycle.get('revision') != snapshot['observation_revision'] or lifecycle.get('generation') != snapshot['generation']:
                    errors.append(snapshot)
                if snapshot['signal'] != 'WAIT': errors.append(snapshot)
        threads = [threading.Thread(target=writer), threading.Thread(target=reader)]
        for thread in threads: thread.start()
        for thread in threads: thread.join(5)
        self.assertTrue(all(not t.is_alive() for t in threads))
        self.assertEqual(errors, [])

if __name__ == '__main__': unittest.main()
