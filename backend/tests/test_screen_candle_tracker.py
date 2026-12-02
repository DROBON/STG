"""Synthetic tracker frames: no verified market, screen or outcome claims."""
import unittest
from backend.candle_intelligence import ScreenCandleTracker
from backend.gate_evaluation import evaluate_gates


def frame(i, second, start='2026-01-01T00:00:00Z', **extra):
    stamp = f'2026-01-01T00:{second // 60:02d}:{second % 60:02d}Z'
    value = {'frame_id': i, 'observed_at': stamp, 'candle_start': start, 'asset': 'EUR/USD',
             'market_type': 'OTC', 'period_seconds': 60, 'scale_id': 'scale-1', 'open': '1', 'high': '1.2',
             'low': '.9', 'close': '1.1', 'closure': 'FORMING'}
    value.update(extra)
    return value


def run(tracker, value, now=None):
    return tracker.observe(value, now or value['observed_at'])


class ScreenCandleTrackerTests(unittest.TestCase):
    def setUp(self):
        self.tracker = ScreenCandleTracker('EUR/USD', 'OTC', 60, 5)

    def test_unanchored_estimate_never_infers_candle_identity_timeframe_or_closure(self):
        tracker = ScreenCandleTracker('EUR/USD', 'OTC', None, 5)
        value = {'frame_id':1, 'observed_at':'2026-01-01T00:00:01Z', 'asset':'EUR/USD', 'market_type':'OTC',
                 'open':'1', 'high':'1.2', 'low':'.9', 'close':'1.1'}
        report, evidence = tracker.observe_unanchored(value, value['observed_at'])
        self.assertEqual((report['status'], report['identity'], report['timeframe'], report['closure']),
                         ('UNANCHORED', 'UNKNOWN', 'UNKNOWN', 'UNKNOWN'))
        self.assertEqual(evidence.quality, 'UNVERIFIED'); self.assertIsNone(evidence.candle_ref)
        self.assertEqual(evidence.values['closure'], 'UNKNOWN')
        self.assertIsNone(tracker.current); self.assertIsNone(tracker.candle_gate_evidence())
        self.assertNotIn('1.2', str(tracker.__dict__))
        report, evidence = tracker.observe_unanchored({**value, 'frame_id':2, 'observed_at':'2026-01-01T00:00:02Z'},
                                                       '2026-01-01T00:00:02Z')
        self.assertEqual(report['identity'], 'UNKNOWN'); self.assertEqual(report['closure'], 'UNKNOWN')
        gates = evaluate_gates({'CANDLE_INTEGRITY':evidence}, evidence.observed_at, {'max_evidence_age_seconds':15})
        self.assertEqual(next(g for g in gates['gates'] if g['id'] == 'CANDLE_INTEGRITY')['status'], 'UNKNOWN')
        self.assertEqual(gates['decision'], 'WAIT')

    def test_unanchored_rejects_forged_context_replay_stale_and_other_market(self):
        tracker = ScreenCandleTracker('EUR/USD', 'NORMAL', None, 5)
        value = {'frame_id':1, 'observed_at':'2026-01-01T00:00:01Z', 'asset':'EUR/USD', 'market_type':'NORMAL',
                 'open':'1', 'high':'1.2', 'low':'.9', 'close':'1.1'}
        bad, evidence = tracker.observe_unanchored({**value, 'candle_start':'2026-01-01T00:00:00Z'}, value['observed_at'])
        self.assertEqual(bad['reason'], 'MALFORMED_FRAME'); self.assertIsNone(evidence)
        self.assertEqual(tracker.observe_unanchored(value, value['observed_at'])[0]['reason'], 'DUPLICATE_OR_OUT_OF_ORDER_FRAME')
        self.assertEqual(tracker.observe_unanchored({**value, 'frame_id':2, 'market_type':'OTC'}, value['observed_at'])[0]['reason'], 'MARKET_CHANGED')
        self.assertEqual(tracker.observe_unanchored({**value, 'frame_id':3, 'observed_at':'2026-01-01T00:00:02Z'},
                                                   '2026-01-01T00:00:10Z')[0]['reason'], 'FRAME_STALE_OR_FUTURE')
        self.assertEqual(tracker.observe(value, value['observed_at'])['reason'], 'TIMEFRAME_UNKNOWN')
        self.assertIsNone(tracker.candle_gate_evidence())

    def test_fresh_frame_cannot_resurrect_an_old_bar_claim(self):
        for closure in ('UNKNOWN', 'CLOSED_CLAIM'):
            tracker = ScreenCandleTracker('EUR/USD', 'NORMAL', 60, 5)
            old = frame(1, 120, market_type='NORMAL', closure=closure)
            result = run(tracker, old)
            self.assertEqual(result['reason'], 'CANDLE_OBSERVATION_TOO_OLD')
            self.assertEqual(result['decision'], 'WAIT')
            self.assertIsNone(tracker.candle_gate_evidence())
            recent = frame(2, 121, start='2026-01-01T00:02:00Z', market_type='NORMAL')
            self.assertEqual(run(tracker, recent)['status'], 'TRACKING')
            self.assertEqual(tracker.candle_gate_evidence().quality, 'UNVERIFIED')

    def test_forming_to_repeated_closure_to_contiguous_next(self):
        first = run(self.tracker, frame(1, 1)); self.assertEqual(first['closure'], 'FORMING')
        second = run(self.tracker, frame(2, 2, high='1.3', low='.8', close='1.2'))
        self.assertEqual(first['identity'], second['identity'])
        closed = run(self.tracker, frame(3, 61, high='1.3', low='.8', close='1.2', closure='CLOSED_CLAIM'))
        self.assertEqual(closed['closure'], 'CLOSED_CLAIM_ONCE')
        stable = run(self.tracker, frame(4, 62, high='1.3', low='.8', close='1.2', closure='CLOSED_CLAIM'))
        self.assertEqual(stable['closure'], 'CLOSED_CLAIM_STABLE')
        self.assertEqual(stable['classification'], 'SCREEN_ESTIMATED')
        self.assertEqual(stable['identity_status'], 'UNVERIFIED_CLAIM')
        evidence = self.tracker.candle_gate_evidence()
        report = evaluate_gates({'CANDLE_INTEGRITY':evidence}, evidence.observed_at, {'max_evidence_age_seconds':15})
        self.assertEqual(next(g for g in report['gates'] if g['id'] == 'CANDLE_INTEGRITY')['status'], 'UNKNOWN')
        self.assertEqual(report['decision'], 'WAIT')
        next_bar = run(self.tracker, frame(5, 63, start='2026-01-01T00:01:00Z'))
        self.assertEqual(next_bar['status'], 'TRACKING')
        self.assertNotEqual(stable['identity'], next_bar['identity'])
        self.assertEqual(next_bar['decision'], 'WAIT')

    def test_duplicate_out_of_order_and_stale_frames_invalidate(self):
        self.assertEqual(run(self.tracker, frame(10, 1))['status'], 'TRACKING')
        self.assertEqual(run(self.tracker, frame(10, 2))['reason'], 'DUPLICATE_OR_OUT_OF_ORDER_FRAME')
        self.assertIsNone(self.tracker.candle_gate_evidence())
        self.assertEqual(run(self.tracker, frame(9, 3))['reason'], 'DUPLICATE_OR_OUT_OF_ORDER_FRAME')
        self.assertEqual(run(self.tracker, frame(11, 1))['reason'], 'DUPLICATE_OR_OUT_OF_ORDER_FRAME')
        stale = frame(12, 3)
        self.assertEqual(run(self.tracker, stale, '2026-01-01T00:00:09Z')['reason'], 'FRAME_STALE_OR_FUTURE')
        future = frame(13, 10)
        self.assertEqual(run(self.tracker, future, '2026-01-01T00:00:09Z')['reason'], 'FRAME_STALE_OR_FUTURE')
        self.assertEqual(run(self.tracker, future)['reason'], 'DUPLICATE_OR_OUT_OF_ORDER_FRAME')

    def test_malformed_frame_consumes_its_valid_id_and_cannot_be_replayed(self):
        self.assertEqual(run(self.tracker, frame(1, 1))['status'], 'TRACKING')
        malformed = frame(2, 2); malformed['extra'] = 'untrusted'
        self.assertEqual(run(self.tracker, malformed)['reason'], 'MALFORMED_FRAME')
        self.assertIsNone(self.tracker.candle_gate_evidence())
        self.assertEqual(run(self.tracker, frame(2, 2))['reason'], 'DUPLICATE_OR_OUT_OF_ORDER_FRAME')
        self.assertEqual(run(self.tracker, frame(3, 3))['status'], 'TRACKING')

    def test_market_scale_and_candle_evolution_reset_segment(self):
        old = run(self.tracker, frame(1, 1))
        self.assertEqual(run(self.tracker, frame(2, 2, scale_id='scale-2'))['reason'], 'SCALE_CHANGED_RECALIBRATION_REQUIRED')
        new = run(self.tracker, frame(3, 3, scale_id='scale-2'))
        self.assertNotEqual(old['identity'], new['identity'])
        self.assertEqual(run(self.tracker, frame(4, 4, scale_id='scale-2', high='1.1'))['reason'], 'INCONSISTENT_CANDLE_EVOLUTION')
        run(self.tracker, frame(5, 5))
        self.assertEqual(run(self.tracker, frame(6, 6, market_type='NORMAL'))['reason'], 'MARKET_CHANGED')
        run(self.tracker, frame(7, 7))
        self.assertEqual(run(self.tracker, frame(8, 8, period_seconds=120))['reason'], 'TIMEFRAME_CHANGED_OR_UNKNOWN')
        self.assertIsNone(self.tracker.candle_gate_evidence())

    def test_unknown_or_inconsistent_close_never_promotes(self):
        unknown = run(self.tracker, frame(1, 1, closure='UNKNOWN'))
        self.assertEqual(unknown['closure'], 'UNKNOWN')
        self.assertEqual(unknown['classification'], 'SCREEN_ESTIMATED')
        self.assertEqual(run(self.tracker, frame(2, 2, closure='CLOSED_CLAIM'))['reason'], 'CANDLE_TIME_OR_CLOSURE_CONFLICT')
        run(self.tracker, frame(3, 3))
        self.assertEqual(run(self.tracker, frame(4, 61))['reason'], 'CANDLE_TIME_OR_CLOSURE_CONFLICT')
        self.assertEqual(run(self.tracker, frame(5, 62, closure='CLOSED_CLAIM'))['closure'], 'CLOSED_CLAIM_ONCE')
        self.assertEqual(run(self.tracker, frame(6, 63, closure='CLOSED_CLAIM', close='1.05'))['reason'], 'CLOSED_CANDLE_CHANGED')

    def test_gap_and_previous_unconfirmed_closure_block(self):
        run(self.tracker, frame(1, 1))
        self.assertEqual(run(self.tracker, frame(2, 61, start='2026-01-01T00:01:00Z'))['reason'], 'PREVIOUS_CLOSURE_UNCONFIRMED')
        run(self.tracker, frame(3, 62, closure='CLOSED_CLAIM'))
        run(self.tracker, frame(4, 63, closure='CLOSED_CLAIM'))
        gap = frame(5, 121, start='2026-01-01T00:02:00Z')
        self.assertEqual(run(self.tracker, gap)['reason'], 'MISSING_OR_OVERLAPPING_CANDLE')

    def test_accepted_candle_watermark_survives_invalid_segment_and_rejects_aba(self):
        tracker = ScreenCandleTracker('EUR/USD', 'NORMAL', 60, 5)
        newer = frame(1, 61, start='2026-01-01T00:01:00Z', market_type='NORMAL')
        accepted = run(tracker, newer)
        self.assertEqual(accepted['status'], 'TRACKING')
        self.assertEqual(run(tracker, frame(2, 62, start='2026-01-01T00:01:00Z',
                                             market_type='NORMAL', scale_id='changed'))['reason'], 'SCALE_CHANGED_RECALIBRATION_REQUIRED')
        old = frame(3, 63, market_type='NORMAL', closure='CLOSED_CLAIM')
        self.assertEqual(run(tracker, old)['reason'], 'OUT_OF_ORDER_CANDLE')
        self.assertIsNone(tracker.candle_gate_evidence())
        self.assertEqual(run(tracker, frame(4, 64, start='2026-01-01T00:01:00Z', market_type='NORMAL'))['status'], 'TRACKING')
        self.assertNotEqual(accepted['identity'], tracker.current['identity'])
        self.assertEqual(tracker.current['closure'], 'FORMING')
        self.assertEqual(tracker.candle_gate_evidence().quality, 'UNVERIFIED')

    def test_invalid_future_start_does_not_poison_accepted_candle_watermark(self):
        tracker = ScreenCandleTracker('EUR/USD', 'NORMAL', 60, 5)
        self.assertEqual(run(tracker, frame(1, 1, market_type='NORMAL'))['status'], 'TRACKING')
        future = frame(2, 2, start='2026-01-01T00:02:00Z', market_type='NORMAL')
        self.assertEqual(run(tracker, future)['reason'], 'CANDLE_TIME_OR_CLOSURE_CONFLICT')
        self.assertEqual(run(tracker, frame(3, 3, market_type='NORMAL'))['status'], 'TRACKING')
        self.assertEqual(tracker.current['bar']['t'].isoformat(), '2026-01-01T00:00:00+00:00')

    def test_bad_time_alignment_ohlc_and_session_isolation(self):
        self.assertEqual(run(self.tracker, frame(1, 1, start='2026-01-01T00:00:01Z'))['reason'], 'MALFORMED_OR_INVALID_CANDLE')
        self.assertEqual(run(self.tracker, frame(2, 2, high='.8'))['reason'], 'MALFORMED_OR_INVALID_CANDLE')
        a = run(self.tracker, frame(3, 3))
        other = ScreenCandleTracker('EUR/USD', 'OTC', 60, 5)
        b = run(other, frame(3, 3))
        self.assertNotEqual(a['identity'], b['identity'])
        self.assertEqual(a['classification'], 'SCREEN_ESTIMATED')
        self.assertEqual(b['classification'], 'SCREEN_ESTIMATED')

if __name__ == '__main__': unittest.main()
