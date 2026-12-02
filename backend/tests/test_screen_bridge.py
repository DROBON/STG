"""Actual bridge contract exercised with synthetic frame metadata, not a device."""
import datetime as dt
import threading
import unittest
from backend.local_bridge import State


def event(t, asset='EUR/USD', market='NORMAL'):
    return {'timestamp':dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat(), 'asset':asset,
            'market_type':market, 'status':'DETECTED', 'source':'ACCESSIBILITY', 'confidence':0.0,
            'quotex_foreground':True}


def start(state, t):
    status = state.status(t)
    return state.start_screen({'instance':status['observation_instance'], 'revision':status['observation_revision']}, t)['lease']


def frame(lease, i, t, **kwargs):
    return {'lease':lease, 'frame_id':i, 'observed_at_ms':int(t * 1000), 'geometry_status':'PARTIAL',
            'candidates':1, 'ocr_status':'OCR_ESTIMATE', **kwargs}


class ScreenBridgeTests(unittest.TestCase):
    def setUp(self):
        self.s = State(); self.now = 1700000000.0
        self.s.update(event(self.now), self.now)

    def test_frame_reaches_real_gate_evaluation_but_never_verifies(self):
        lease = start(self.s, self.now)
        result = self.s.screen_frame(frame(lease, 1, self.now), self.now)
        self.assertEqual(result['signal'], 'WAIT')
        self.assertEqual(result['k3'], {'status':'BLOCKED', 'decision':'WAIT', 'performed':False,
            'reasons':['NO_TRUSTED_FRESH_SOURCE','NO_VERIFIED_CLOSED_CANDLE','NO_CANDIDATE_BOUND_FINAL_ACQUISITION']})
        self.assertEqual(result['screen_diagnostic']['classification'], 'CLIENT_CLAIM')
        self.assertEqual(result['screen_diagnostic']['candle_closure'], 'UNKNOWN')
        self.assertEqual(result['screen_diagnostic']['candle_tracking'], {'status':'UNKNOWN', 'identity':'UNKNOWN',
                         'timeframe':'UNKNOWN', 'scale':'UNKNOWN', 'closure':'UNKNOWN', 'decision':'WAIT'})
        gates = {g['id']:g for g in result['gate_evaluation']['gates']}
        self.assertEqual(len(gates), 28)
        self.assertEqual(gates['SCREEN_CURRENT']['status'], 'UNKNOWN')
        self.assertEqual(gates['EXTRACTION_QUALITY']['status'], 'UNKNOWN')
        self.assertEqual(gates['SCREEN_CURRENT']['provenance']['status'], 'CLIENT_CLAIM')
        self.assertTrue(all(g['status'] == 'UNKNOWN' for g in gates.values()))
        self.assertEqual(self.s.status(self.now + 7)['screen_diagnostic']['status'], 'UNAVAILABLE')
        self.assertEqual(self.s.status(self.now + 7)['signal'], 'WAIT')

    def test_replay_stale_switch_and_cross_instance_fail_closed(self):
        lease = start(self.s, self.now)
        self.s.screen_frame(frame(lease, 1, self.now), self.now)
        with self.assertRaises(ValueError): self.s.screen_frame(frame(lease, 1, self.now), self.now)
        with self.assertRaises(ValueError): self.s.screen_frame(frame(lease, 2, self.now + 1), self.now + 1)
        lease = start(self.s, self.now)
        self.s.update(event(self.now + 1, market='OTC'), self.now + 1)
        with self.assertRaises(ValueError): self.s.screen_frame(frame(lease, 2, self.now + 1), self.now + 1)
        other = State(); other.update(event(self.now + 1, market='OTC'), self.now + 1)
        status = self.s.status(self.now + 1)
        with self.assertRaises(ValueError): other.start_screen({'instance':status['observation_instance'], 'revision':status['observation_revision']}, self.now + 1)
        with self.assertRaises(ValueError): start(self.s, self.now + 1)
        self.s.update(event(self.now + 2, market='NORMAL'), self.now + 2)
        lease = start(self.s, self.now + 2)
        with self.assertRaises(ValueError): self.s.screen_frame(frame(lease, 1, self.now + 2), self.now + 9)

    def test_opt_in_estimate_reaches_candle_gate_but_never_becomes_verified(self):
        lease = start(self.s, self.now)
        estimate = {'open':'1.125', 'high':'1.200', 'low':'1.000', 'close':'1.175'}
        result = self.s.screen_frame(frame(lease, 1, self.now, estimate=estimate), self.now)
        self.assertTrue(result['screen_diagnostic']['estimate_processed'])
        self.assertEqual(result['screen_diagnostic']['candle_tracking'], {'status':'UNANCHORED', 'identity':'UNKNOWN',
                         'timeframe':'UNKNOWN', 'scale':'UNKNOWN', 'closure':'UNKNOWN', 'decision':'WAIT'})
        self.assertEqual(self.s.status(self.now)['screen_diagnostic']['candle_tracking']['status'], 'UNKNOWN')
        self.assertNotIn('estimate', result['screen_diagnostic'])
        self.assertNotIn('1.125', str(result))
        self.assertNotIn('1.125', str(self.s.screen_lease))
        tracker = self.s.screen_lease['tracker']
        self.assertEqual((tracker.period, tracker.last_frame_id, tracker.market_type), (None, 1, 'NORMAL'))
        self.assertIsNone(tracker.current)
        self.assertNotIn('1.125', str(tracker.__dict__))
        later_gate = next(g for g in self.s.status(self.now)['gate_evaluation']['gates'] if g['id'] == 'CANDLE_INTEGRITY')
        self.assertIsNone(later_gate['provenance'])
        gate = next(g for g in result['gate_evaluation']['gates'] if g['id'] == 'CANDLE_INTEGRITY')
        self.assertEqual(gate['status'], 'UNKNOWN')
        self.assertEqual(gate['evidence_source'], 'SCREEN_ESTIMATED')
        self.assertEqual(gate['provenance']['status'], 'CLIENT_CLAIM')
        self.assertEqual(result['signal'], 'WAIT')
        invalid = {**estimate, 'high':'0.9'}
        with self.assertRaises(ValueError): self.s.screen_frame(frame(lease, 2, self.now + 1, estimate=invalid), self.now + 1)
        self.assertEqual(self.s.status(self.now + 1)['screen_diagnostic']['status'], 'UNAVAILABLE')

    def test_same_frame_research_is_unconfirmed_ephemeral_and_has_no_history(self):
        lease = start(self.s, self.now)
        estimate = {'open':'1.10', 'high':'1.20', 'low':'1.00', 'close':'1.10'}
        result = self.s.screen_frame(frame(lease, 1, self.now, estimate=estimate), self.now)
        research = result['screen_diagnostic']['single_frame_research']
        self.assertEqual(research['shapes'], ['DOJI', 'LONG_LEGGED_DOJI', 'SPINNING_TOP'])
        self.assertEqual((research['status'], research['frame_id'], research['source']),
                         ('SINGLE_FRAME_UNVERIFIED', 1, 'SCREEN_ESTIMATED'))
        self.assertEqual((research['identity'], research['closure'], research['confirmation'], research['decision']),
                         ('UNKNOWN', 'UNKNOWN', 'UNCONFIRMED', 'BLOCK'))
        self.assertEqual((research['indicators'], research['zones'], research['multi_timeframe']),
                         ('UNKNOWN', 'UNKNOWN', 'UNKNOWN'))
        self.assertEqual(result['signal'], 'WAIT')
        self.assertNotIn('1.10', str(result)); self.assertNotIn('DOJI', str(self.s.screen_lease))
        self.assertEqual(self.s.status(self.now)['screen_diagnostic']['single_frame_research'],
                         {'status':'UNKNOWN', 'decision':'BLOCK'})
        later = self.s.screen_frame(frame(lease, 2, self.now + 1), self.now + 1)
        self.assertEqual(later['screen_diagnostic']['single_frame_research']['status'], 'UNKNOWN')
        self.s.update(event(self.now + 2, market='OTC'), self.now + 2)
        with self.assertRaises(ValueError): self.s.screen_frame(frame(lease, 3, self.now + 2, estimate=estimate), self.now + 2)
        with self.assertRaises(ValueError): start(self.s, self.now + 2)
        self.assertEqual(self.s.status(self.now + 2)['signal'], 'WAIT')

    def test_estimate_and_otc_switch_race_cannot_mix_scope_or_persist_research(self):
        estimate = {'open':'1.10', 'high':'1.20', 'low':'1.00', 'close':'1.10'}
        for _ in range(20):
            state = State(); state.update(event(self.now), self.now); lease = start(state, self.now)
            barrier = threading.Barrier(2); results = []
            def observe():
                barrier.wait()
                try: results.append(state.screen_frame(frame(lease, 1, self.now + 1, estimate=estimate), self.now + 1))
                except ValueError: results.append(None)
            def switch():
                barrier.wait(); state.update(event(self.now + 1, market='OTC'), self.now + 1)
            threads = [threading.Thread(target=observe), threading.Thread(target=switch)]
            for thread in threads: thread.start()
            for thread in threads: thread.join(timeout=2); self.assertFalse(thread.is_alive())
            self.assertEqual(len(results), 1)
            if results[0] is not None:
                result = results[0]
                self.assertEqual(result['detection']['market_type'], 'NORMAL')
                self.assertEqual(result['screen_diagnostic']['single_frame_research']['confirmation'], 'UNCONFIRMED')
                self.assertEqual(result['signal'], 'WAIT')
            final = state.status(self.now + 1)
            self.assertEqual((final['detection']['market_type'], final['signal']), ('OTC', 'WAIT'))
            self.assertEqual(final['screen_diagnostic']['status'], 'UNAVAILABLE')
            self.assertIsNone(state.screen_lease)
            with self.assertRaises(ValueError): start(state, self.now + 1)

    def test_opt_in_timeframe_ocr_claim_never_becomes_verified_or_retained(self):
        lease = start(self.s, self.now)
        result = self.s.screen_frame(frame(lease, 1, self.now, timeframe_seconds=300), self.now)
        self.assertTrue(result['screen_diagnostic']['timeframe_processed'])
        self.assertEqual(result['screen_diagnostic']['timeframe'], 'UNKNOWN')
        gate = next(g for g in result['gate_evaluation']['gates'] if g['id'] == 'TIMEFRAME_VERIFIED')
        self.assertEqual((gate['status'], gate['evidence_source']), ('UNKNOWN', 'OCR_ESTIMATE'))
        self.assertEqual(gate['provenance']['status'], 'CLIENT_CLAIM')
        self.assertNotIn('timeframe_seconds', self.s.screen_lease['frame'])
        self.assertIsNone(self.s.screen_lease['tracker'].period)
        later = next(g for g in self.s.status(self.now)['gate_evaluation']['gates'] if g['id'] == 'TIMEFRAME_VERIFIED')
        self.assertIsNone(later['provenance'])
        with self.assertRaises(ValueError):
            self.s.screen_frame(frame(lease, 2, self.now + 1, timeframe_seconds=True), self.now + 1)
        self.assertEqual(self.s.status(self.now + 1)['screen_diagnostic']['status'], 'UNAVAILABLE')

    def test_scoped_chart_session_and_timeframe_changes_revoke_lease(self):
        session = '12345678-1234-4abc-8def-123456789abc'
        lease = start(self.s, self.now)
        result = self.s.screen_frame(frame(lease, 1, self.now, timeframe_seconds=60, chart_session=session), self.now)
        context = result['screen_diagnostic']['chart_context']
        self.assertEqual(context, {'status':'CLAIM_UNVERIFIED', 'session_claim':session, 'asset_claim':'EUR/USD',
                                   'market_type_claim':'NORMAL', 'period_seconds_claim':60, 'account':'UNKNOWN', 'decision':'WAIT'})
        self.assertEqual(result['signal'], 'WAIT')
        self.assertEqual(self.s.screen_frame(frame(lease, 2, self.now + 1), self.now + 1)['screen_diagnostic']['chart_context']['status'], 'UNKNOWN')
        with self.assertRaisesRegex(ValueError, 'context changed'):
            self.s.screen_frame(frame(lease, 3, self.now + 2, timeframe_seconds=300, chart_session=session), self.now + 2)
        self.assertEqual(self.s.status(self.now + 2)['screen_diagnostic']['status'], 'UNAVAILABLE')
        lease = start(self.s, self.now + 2)
        self.s.screen_frame(frame(lease, 4, self.now + 3, timeframe_seconds=60, chart_session=session), self.now + 3)
        with self.assertRaisesRegex(ValueError, 'context changed'):
            self.s.screen_frame(frame(lease, 5, self.now + 4, timeframe_seconds=60,
                                      chart_session='12345678-1234-4abc-8def-123456789abd'), self.now + 4)
        self.assertEqual(self.s.status(self.now + 4)['signal'], 'WAIT')

    def test_invalid_chart_session_and_legacy_timeframe_conflicts_fail_closed(self):
        session = '12345678-1234-4abc-8def-123456789abc'
        for fields in ({'chart_session':session}, {'timeframe_seconds':60, 'chart_session':'bad'},
                       {'timeframe_seconds':60, 'chart_session':session.upper()}):
            state = State(); state.update(event(self.now), self.now); lease = start(state, self.now)
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                state.screen_frame(frame(lease, 1, self.now, **fields), self.now)
            self.assertEqual(state.status(self.now)['screen_diagnostic']['status'], 'UNAVAILABLE')
        lease = start(self.s, self.now)
        self.s.screen_frame(frame(lease, 1, self.now, timeframe_seconds=60), self.now)
        with self.assertRaisesRegex(ValueError, 'context changed'):
            self.s.screen_frame(frame(lease, 2, self.now + 1, timeframe_seconds=300), self.now + 1)
        self.assertEqual(self.s.status(self.now + 1)['signal'], 'WAIT')

    def test_four_hour_claim_is_unverified_ephemeral_and_still_wait(self):
        lease = start(self.s, self.now)
        result = self.s.screen_frame(frame(lease, 1, self.now, timeframe_seconds=14400), self.now)
        gate = next(g for g in result['gate_evaluation']['gates'] if g['id'] == 'TIMEFRAME_VERIFIED')
        self.assertEqual((gate['status'], gate['evidence_source']), ('UNKNOWN', 'OCR_ESTIMATE'))
        self.assertTrue(result['screen_diagnostic']['timeframe_processed'])
        self.assertNotIn('timeframe_seconds', self.s.screen_lease['frame'])
        self.assertEqual(result['signal'], 'WAIT')

    def test_timeframe_claim_schema_and_market_switch_fail_closed(self):
        for value in (None, True, 301, -1, '300', [300]):
            with self.subTest(value=value):
                state = State(); state.update(event(self.now), self.now)
                lease = start(state, self.now)
                with self.assertRaises(ValueError):
                    state.screen_frame(frame(lease, 1, self.now, timeframe_seconds=value), self.now)
                self.assertEqual(state.status(self.now)['screen_diagnostic']['status'], 'UNAVAILABLE')
        lease = start(self.s, self.now)
        with self.assertRaises(ValueError):
            self.s.screen_frame(frame(lease, 1, self.now, geometry_status='MISSING', candidates=0, timeframe_seconds=300), self.now)
        lease = start(self.s, self.now)
        self.s.screen_frame(frame(lease, 1, self.now, timeframe_seconds=300), self.now)
        self.s.update(event(self.now + 1, market='OTC'), self.now + 1)
        with self.assertRaises(ValueError):
            self.s.screen_frame(frame(lease, 2, self.now + 1, timeframe_seconds=300), self.now + 1)
        new = self.s.status(self.now + 1)
        self.assertEqual(new['detection']['market_type'], 'OTC')
        self.assertIsNone(next(g for g in new['gate_evaluation']['gates'] if g['id'] == 'TIMEFRAME_VERIFIED')['provenance'])
        self.assertEqual(new['signal'], 'WAIT')

    def test_delayed_pre_ticket_frame_cannot_finish_rescan(self):
        lease = start(self.s, self.now)
        self.s.screen_frame(frame(lease, 1, self.now), self.now)
        # Frame 2 was reportedly captured after frame 1 but before ticket issue;
        # a delayed delivery must not count as the requested fresh recheck.
        ticket = self.s.start_screen_rescan({'lease':lease, 'frame_id':1}, self.now + 2)['rescan']
        self.s.screen_frame(frame(lease, 2, self.now + 1), self.now + 2)
        with self.assertRaises(ValueError):
            self.s.finish_screen_rescan({'lease':lease, 'rescan':ticket, 'frame_id':2}, self.now + 2)
        self.s.screen_frame(frame(lease, 3, self.now + 3), self.now + 3)
        with self.assertRaises(ValueError):
            self.s.finish_screen_rescan({'lease':lease, 'rescan':ticket, 'frame_id':3}, self.now + 3)
        self.assertEqual(self.s.status(self.now + 3)['signal'], 'WAIT')

    def test_frame_at_ticket_issue_is_not_strictly_new(self):
        lease = start(self.s, self.now)
        self.s.screen_frame(frame(lease, 1, self.now), self.now)
        ticket = self.s.start_screen_rescan({'lease':lease, 'frame_id':1}, self.now + 1)['rescan']
        self.s.screen_frame(frame(lease, 2, self.now + 1), self.now + 1)
        with self.assertRaises(ValueError):
            self.s.finish_screen_rescan({'lease':lease, 'rescan':ticket, 'frame_id':2}, self.now + 1)
        self.assertEqual(self.s.status(self.now + 1)['signal'], 'WAIT')

    def test_diagnostic_rescan_rechecks_all_gates_atomically_and_consumes_ticket(self):
        lease = start(self.s, self.now)
        self.s.screen_frame(frame(lease, 1, self.now), self.now)
        ticket = self.s.start_screen_rescan({'lease':lease, 'frame_id':1}, self.now)['rescan']
        self.s.screen_frame(frame(lease, 2, self.now + 1), self.now + 1)
        result = self.s.finish_screen_rescan({'lease':lease, 'rescan':ticket, 'frame_id':2}, self.now + 1)
        self.assertEqual((result['state'], result['classification']), ('WAIT', 'CLIENT_CLAIM'))
        self.assertEqual((result['status']['k3']['status'], result['status']['k3']['performed']), ('BLOCKED', False))
        self.assertEqual((result['baseline_frame_id'], result['frame_id']), (1, 2))
        self.assertEqual(len(result['status']['gate_evaluation']['gates']), 28)
        self.assertTrue(all(g['status'] == 'UNKNOWN' for g in result['status']['gate_evaluation']['gates']))
        gate = next(g for g in result['status']['gate_evaluation']['gates'] if g['id'] == 'FINAL_RESCAN')
        self.assertEqual((gate['evidence_source'], gate['source_frame_id']), ('SCREEN', 2))
        self.assertEqual(gate['provenance']['status'], 'CLIENT_CLAIM')
        self.assertIsNone(next(g for g in self.s.status(self.now + 1)['gate_evaluation']['gates'] if g['id'] == 'FINAL_RESCAN')['provenance'])
        self.assertEqual(result['status']['signal'], 'WAIT')
        with self.assertRaises(ValueError):
            self.s.finish_screen_rescan({'lease':lease, 'rescan':ticket, 'frame_id':2}, self.now + 1)

    def test_scoped_rescan_cannot_cross_missing_claim_or_reappear_after_unknown(self):
        session = '12345678-1234-4abc-8def-123456789abc'
        scope = {'timeframe_seconds':60, 'chart_session':session}
        lease = start(self.s, self.now)
        self.s.screen_frame(frame(lease, 1, self.now, **scope), self.now)
        ticket = self.s.start_screen_rescan({'lease':lease, 'frame_id':1}, self.now)['rescan']
        self.s.screen_frame(frame(lease, 2, self.now + 1), self.now + 1)
        self.s.screen_frame(frame(lease, 3, self.now + 2, **scope), self.now + 2)
        with self.assertRaises(ValueError):
            self.s.finish_screen_rescan({'lease':lease, 'rescan':ticket, 'frame_id':3}, self.now + 2)
        ticket = self.s.start_screen_rescan({'lease':lease, 'frame_id':3}, self.now + 2)['rescan']
        self.s.screen_frame(frame(lease, 4, self.now + 3, **scope), self.now + 3)
        result = self.s.finish_screen_rescan({'lease':lease, 'rescan':ticket, 'frame_id':4}, self.now + 3)
        self.assertEqual(result['state'], 'WAIT')
        self.assertEqual(result['status']['screen_diagnostic']['candle_closure'], 'UNKNOWN')
        self.s.screen_frame(frame(lease, 5, self.now + 4), self.now + 4)
        ticket = self.s.start_screen_rescan({'lease':lease, 'frame_id':5}, self.now + 4)['rescan']
        self.s.screen_frame(frame(lease, 6, self.now + 5, **scope), self.now + 5)
        with self.assertRaises(ValueError):
            self.s.finish_screen_rescan({'lease':lease, 'rescan':ticket, 'frame_id':6}, self.now + 5)
        self.assertEqual(self.s.status(self.now + 5)['signal'], 'WAIT')

    def test_rescan_cannot_cross_sampled_unknown_or_failed_ocr(self):
        for bad in ('OCR_UNKNOWN', 'OCR_FAILED'):
            with self.subTest(ocr=bad):
                state = State(); state.update(event(self.now), self.now); lease = start(state, self.now)
                state.screen_frame(frame(lease, 1, self.now), self.now)
                ticket = state.start_screen_rescan({'lease':lease, 'frame_id':1}, self.now)['rescan']
                state.screen_frame(frame(lease, 2, self.now + 1, ocr_status=bad), self.now + 1)
                with self.assertRaises(ValueError): state.start_screen_rescan({'lease':lease, 'frame_id':2}, self.now + 1)
                state.screen_frame(frame(lease, 3, self.now + 2), self.now + 2)
                with self.assertRaises(ValueError): state.finish_screen_rescan({'lease':lease, 'rescan':ticket, 'frame_id':3}, self.now + 2)
                ticket = state.start_screen_rescan({'lease':lease, 'frame_id':3}, self.now + 2)['rescan']
                state.screen_frame(frame(lease, 4, self.now + 3, ocr_status='NOT_SAMPLED'), self.now + 3)
                self.assertEqual(state.finish_screen_rescan({'lease':lease, 'rescan':ticket, 'frame_id':4}, self.now + 3)['state'], 'WAIT')
                self.assertEqual(state.status(self.now + 3)['signal'], 'WAIT')

    def test_rescan_invalidates_on_revision_blank_expiry_and_stale_latest_frame(self):
        lease = start(self.s, self.now)
        self.s.screen_frame(frame(lease, 1, self.now), self.now)
        def begin(i, at): return self.s.start_screen_rescan({'lease':lease, 'frame_id':i}, at)['rescan']
        ticket = begin(1, self.now)
        self.s.screen_frame(frame(lease, 2, self.now + 1, geometry_status='BLANK_FRAME', candidates=0), self.now + 1)
        self.s.screen_frame(frame(lease, 3, self.now + 2), self.now + 2)
        with self.assertRaises(ValueError): self.s.finish_screen_rescan({'lease':lease, 'rescan':ticket, 'frame_id':3}, self.now + 2)
        ticket = begin(3, self.now + 2)
        self.s.screen_frame(frame(lease, 4, self.now + 3), self.now + 3)
        self.s.screen_frame(frame(lease, 5, self.now + 4), self.now + 4)
        with self.assertRaises(ValueError): self.s.finish_screen_rescan({'lease':lease, 'rescan':ticket, 'frame_id':4}, self.now + 4)
        with self.assertRaises(ValueError): self.s.finish_screen_rescan({'lease':lease, 'rescan':ticket, 'frame_id':5}, self.now + 4)
        ticket = begin(5, self.now + 4)
        self.s.screen_frame(frame(lease, 6, self.now + 5), self.now + 5)
        with self.assertRaises(ValueError): self.s.finish_screen_rescan({'lease':lease, 'rescan':ticket, 'frame_id':6}, self.now + 10)
        self.s.update(event(self.now + 11, market='OTC'), self.now + 11)
        with self.assertRaises(ValueError): self.s.finish_screen_rescan({'lease':lease, 'rescan':ticket, 'frame_id':6}, self.now + 11)

    def test_stop_and_malformed_frame_revoke_rescan_ticket(self):
        lease = start(self.s, self.now)
        self.s.screen_frame(frame(lease, 1, self.now), self.now)
        ticket = self.s.start_screen_rescan({'lease':lease, 'frame_id':1}, self.now)['rescan']
        self.s.stop_screen({'lease':lease})
        with self.assertRaises(ValueError):
            self.s.finish_screen_rescan({'lease':lease, 'rescan':ticket, 'frame_id':1}, self.now + 1)
        lease = start(self.s, self.now + 1)
        self.s.screen_frame(frame(lease, 2, self.now + 1), self.now + 1)
        ticket = self.s.start_screen_rescan({'lease':lease, 'frame_id':2}, self.now + 1)['rescan']
        with self.assertRaises(ValueError): self.s.screen_frame(frame(lease, 3, self.now + 2, verified=True), self.now + 2)
        with self.assertRaises(ValueError):
            self.s.finish_screen_rescan({'lease':lease, 'rescan':ticket, 'frame_id':3}, self.now + 2)
        self.assertEqual(self.s.status(self.now + 2)['screen_diagnostic']['status'], 'UNAVAILABLE')

    def test_rescan_rejects_cross_lease_and_revision_change(self):
        lease = start(self.s, self.now)
        self.s.screen_frame(frame(lease, 1, self.now), self.now)
        ticket = self.s.start_screen_rescan({'lease':lease, 'frame_id':1}, self.now)['rescan']
        self.s.screen_frame(frame(lease, 2, self.now + 1), self.now + 1)
        with self.assertRaises(ValueError):
            self.s.finish_screen_rescan({'lease':lease, 'rescan':'f' * 32, 'frame_id':2}, self.now + 1)
        self.s.update(event(self.now + 2, market='OTC'), self.now + 2)
        with self.assertRaises(ValueError): start(self.s, self.now + 2)  # OTC cannot lease screen analysis.
        self.assertEqual(self.s.status(self.now + 2)['detection']['market_type'], 'OTC')
        self.s.update(event(self.now + 3, market='NORMAL'), self.now + 3)
        new_lease = start(self.s, self.now + 3)
        self.s.screen_frame(frame(new_lease, 1, self.now + 3), self.now + 3)
        with self.assertRaises(ValueError):
            self.s.finish_screen_rescan({'lease':new_lease, 'rescan':ticket, 'frame_id':1}, self.now + 3)
        self.assertEqual(self.s.status(self.now + 2)['signal'], 'WAIT')

    def test_rescan_and_market_switch_race_never_mixes_context(self):
        lease = start(self.s, self.now)
        self.s.screen_frame(frame(lease, 1, self.now), self.now)
        ticket = self.s.start_screen_rescan({'lease':lease, 'frame_id':1}, self.now)['rescan']
        self.s.screen_frame(frame(lease, 2, self.now + 1), self.now + 1)
        barrier = threading.Barrier(3); results = []
        def rescan():
            barrier.wait()
            try: results.append(self.s.finish_screen_rescan({'lease':lease, 'rescan':ticket, 'frame_id':2}, self.now + 1))
            except ValueError: results.append(None)
        def switch():
            barrier.wait(); self.s.update(event(self.now + 1, asset='GBP/USD', market='OTC'), self.now + 1)
        threads = [threading.Thread(target=rescan), threading.Thread(target=switch)]
        for thread in threads: thread.start()
        barrier.wait()
        for thread in threads: thread.join(2)
        self.assertTrue(all(not t.is_alive() for t in threads)); self.assertEqual(len(results), 1)
        if results[0] is not None:
            status = results[0]['status']
            self.assertEqual((status['detection']['asset'], status['detection']['market_type']), ('EUR/USD', 'NORMAL'))
            self.assertEqual(status['screen_diagnostic']['frame_id'], 2)
            self.assertEqual(status['signal'], 'WAIT')
        current = self.s.status(self.now + 1)
        self.assertEqual((current['detection']['asset'], current['detection']['market_type']), ('GBP/USD', 'OTC'))
        self.assertEqual(current['screen_diagnostic']['status'], 'UNAVAILABLE')
        self.assertEqual(current['signal'], 'WAIT')

    def test_competing_rescan_commits_have_one_winner(self):
        lease = start(self.s, self.now)
        self.s.screen_frame(frame(lease, 1, self.now), self.now)
        ticket = self.s.start_screen_rescan({'lease':lease, 'frame_id':1}, self.now)['rescan']
        self.s.screen_frame(frame(lease, 2, self.now + 1), self.now + 1)
        barrier = threading.Barrier(3); results = []
        def run():
            barrier.wait()
            try: results.append(self.s.finish_screen_rescan({'lease':lease, 'rescan':ticket, 'frame_id':2}, self.now + 1)['state'])
            except ValueError: results.append('REJECTED')
        threads = [threading.Thread(target=run) for _ in range(2)]
        for thread in threads: thread.start()
        barrier.wait()
        for thread in threads: thread.join(2)
        self.assertEqual(sorted(results), ['REJECTED', 'WAIT'])

    def test_blank_or_unchanged_frame_clears_frame_gate_evidence(self):
        lease = start(self.s, self.now)
        self.s.screen_frame(frame(lease, 1, self.now), self.now)
        blank = frame(lease, 2, self.now + 1, geometry_status='BLANK_FRAME', candidates=0, ocr_status='NOT_SAMPLED')
        result = self.s.screen_frame(blank, self.now + 1)
        self.assertEqual(result['screen_diagnostic']['geometry_status'], 'BLANK_FRAME')
        self.assertEqual(result['screen_diagnostic']['candle_tracking']['status'], 'INVALID')
        self.assertEqual(result['screen_diagnostic']['candle_tracking']['closure'], 'UNKNOWN')
        gates = {g['id']:g for g in result['gate_evaluation']['gates']}
        self.assertIsNone(gates['SCREEN_CURRENT']['provenance'])
        self.assertIsNone(gates['EXTRACTION_QUALITY']['provenance'])
        self.assertEqual(result['signal'], 'WAIT')

    def test_lease_restart_cannot_replay_a_previous_frame_or_precede_header(self):
        lease = start(self.s, self.now)
        with self.assertRaises(ValueError): self.s.screen_frame(frame(lease, 1, self.now - 1), self.now)
        lease = start(self.s, self.now)
        self.s.screen_frame(frame(lease, 1, self.now), self.now)
        lease = start(self.s, self.now)
        with self.assertRaises(ValueError): self.s.screen_frame(frame(lease, 1, self.now), self.now)
        lease = start(self.s, self.now + 1)
        self.assertEqual(self.s.screen_frame(frame(lease, 1, self.now + 1), self.now + 1)['signal'], 'WAIT')

    def test_concurrent_refresh_invalidates_frame_and_stop(self):
        lease = start(self.s, self.now)
        self.s.screen_frame(frame(lease, 1, self.now), self.now)
        self.s.stop_screen({'lease':lease})
        with self.assertRaises(ValueError): self.s.screen_frame(frame(lease, 2, self.now + 1), self.now + 1)
        lease = start(self.s, self.now)
        done = threading.Event(); result = []
        def delayed():
            done.wait(2)
            try: self.s.screen_frame(frame(lease, 3, self.now + 1), self.now + 1); result.append('accepted')
            except ValueError: result.append('rejected')
        thread = threading.Thread(target=delayed); thread.start()
        self.s.update(event(self.now + 1), self.now + 1); done.set(); thread.join(2)
        self.assertFalse(thread.is_alive()); self.assertEqual(result, ['rejected'])
        self.assertEqual(self.s.status(self.now + 1)['signal'], 'WAIT')

    def test_mid_lifetime_rollback_revokes_header_frame_and_ticket(self):
        lease = start(self.s, self.now)
        self.s.screen_frame(frame(lease, 1, self.now), self.now)
        ticket = self.s.start_screen_rescan({'lease':lease, 'frame_id':1}, self.now)['rescan']
        self.s.status(self.now + 2)
        rollback = self.s.status(self.now + 1)
        self.assertEqual(rollback['detection']['status'], 'STALE')
        self.assertEqual(rollback['screen_diagnostic']['status'], 'UNAVAILABLE')
        self.assertEqual(rollback['decision_lifecycle']['reason'], 'CLOCK_CHANGED')
        self.assertTrue(all(g['provenance'] is None for g in rollback['gate_evaluation']['gates']))
        with self.assertRaises(ValueError): self.s.screen_frame(frame(lease, 2, self.now + 3), self.now + 3)
        with self.assertRaises(ValueError):
            self.s.finish_screen_rescan({'lease':lease, 'rescan':ticket, 'frame_id':2}, self.now + 3)
        self.assertEqual(self.s.status(self.now + 3)['signal'], 'WAIT')

    def test_clock_rollback_and_expiry_never_restore_screen_claim(self):
        lease = start(self.s, self.now + 1)
        self.s.screen_frame(frame(lease, 1, self.now + 1), self.now + 1)
        self.assertEqual(self.s.status(self.now + 0.5)['screen_diagnostic']['status'], 'UNAVAILABLE')
        self.assertEqual(self.s.status(self.now + 2)['screen_diagnostic']['status'], 'UNAVAILABLE')
        # Clock rollback revoked the header claim too; a new revision is required.
        self.s.update(event(self.now + 2), self.now + 2)
        lease = start(self.s, self.now + 2)
        self.s.screen_frame(frame(lease, 2, self.now + 2), self.now + 2)
        self.assertEqual(self.s.status(self.now + 9)['screen_diagnostic']['status'], 'UNAVAILABLE')
        self.assertEqual(self.s.status(self.now + 3)['screen_diagnostic']['status'], 'UNAVAILABLE')

    def test_malformed_current_lease_clears_evidence_but_other_lease_cannot(self):
        lease = start(self.s, self.now)
        self.s.screen_frame(frame(lease, 1, self.now), self.now)
        with self.assertRaises(ValueError): self.s.screen_frame(frame('f' * 32, 2, self.now + 1, verified=True), self.now + 1)
        self.assertEqual(self.s.status(self.now + 1)['screen_diagnostic']['frame_id'], 1)
        with self.assertRaises(ValueError): self.s.screen_frame(frame(lease, 2, self.now + 1, verified=True), self.now + 1)
        self.assertEqual(self.s.status(self.now + 1)['screen_diagnostic']['status'], 'UNAVAILABLE')
        with self.assertRaises(ValueError): self.s.screen_frame(frame(lease, 3, self.now + 2), self.now + 2)

    def test_malformed_and_forged_values_rejected(self):
        lease = start(self.s, self.now)
        for bad in ({'ocr_text':'1.2'}, {'candidates':129}, {'frame_id':True}, {'observed_at_ms':True},
                    {'geometry_status':'VERIFIED'}, {'ocr_status':'VERIFIED'}, {'verified':True}):
            with self.subTest(bad=bad), self.assertRaises(ValueError): self.s.screen_frame(frame(lease, 1, self.now, **bad), self.now)
        self.assertEqual(self.s.status(self.now)['screen_diagnostic']['status'], 'UNAVAILABLE')
