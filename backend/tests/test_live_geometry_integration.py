"""Android wire-contract fixtures through the real bridge and tracker; no device/feed claim."""
import datetime as dt
import json
import unittest
from unittest.mock import patch

from backend.local_bridge import State
from backend.screen_research_eligibility import screen_research_eligibility

SEGMENT = '12345678-1234-4abc-8def-123456789abc'
OTHER = '12345678-1234-4abc-8def-123456789abd'


def event(t, asset='EUR/USD', market='NORMAL'):
    return {'timestamp':dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat(), 'asset':asset,
            'market_type':market, 'status':'DETECTED', 'source':'ACCESSIBILITY', 'confidence':0.0,
            'quotex_foreground':True}


def lease(state, now):
    s = state.status(now)
    return state.start_screen({'instance':s['observation_instance'], 'revision':s['observation_revision']}, now)['lease']


def frame(token, i, at, samples=None, segment=SEGMENT, generation=3, elapsed=None, **extra):
    return {'lease':token, 'frame_id':i, 'observed_at_ms':int(at * 1000), 'geometry_status':'PARTIAL',
            'candidates':2, 'ocr_status':'NOT_SAMPLED', 'geometry_association':{
                'frame_id':i, 'segment_id':segment, 'capture_generation':generation,
                'elapsed_ms':1000*i if elapsed is None else elapsed, 'samples':i if samples is None else samples}, **extra}


class LiveGeometryIntegration(unittest.TestCase):
    def setUp(self):
        self.t = 1700000000
        self.state = State(); self.state.update(event(self.t), self.t)
        self.lease = lease(self.state, self.t)

    def send(self, i, **kw):
        return self.state.screen_frame(frame(self.lease, i, self.t + i, **kw), self.t + i)

    def test_contract_tracker_eligibility_and_response_only_shapes(self):
        a = self.send(2)['screen_diagnostic']
        self.assertEqual((a['geometry_tracking']['status'], a['geometry_tracking']['reason']), ('UNANCHORED','FIRST_DELIVERED_FRAME'))
        estimate = {'open':'1.10', 'high':'1.20', 'low':'1.00', 'close':'1.10'}
        b = self.send(3, estimate=estimate, timeframe_seconds=60)['screen_diagnostic']
        tracking = b['geometry_tracking']; eligibility = b['research_eligibility']; research = b['single_frame_research']
        self.assertEqual((tracking['reason'], tracking['delivered_samples']), ('CONSECUTIVE_CLIENT_CLAIMS', 2))
        self.assertEqual((tracking['validation'], tracking['identity'], tracking['closure']), ('CLIENT_CLAIM','UNKNOWN','UNKNOWN'))
        self.assertEqual(eligibility['exploratory_shape'], 'RESPONSE_ONLY')
        for key in ('indicators','pattern_lifecycle','zones','multi_timeframe','history'):
            self.assertEqual(eligibility[key]['status'], 'BLOCK')
        self.assertEqual(eligibility['multi_timeframe']['reason'], 'NO_INDEPENDENT_TIMEFRAME_METADATA')
        self.assertEqual(research['input_context']['frame_id'], 3)
        self.assertEqual(research['input_context']['capture_generation'], 3)
        self.assertEqual(research['input_context']['timeframe_seconds_claim'], 60)
        self.assertIsNone(research['input_context']['candle_ref'])
        self.assertEqual((research['confirmation'], research['closure'], research['decision']), ('UNCONFIRMED','UNKNOWN','BLOCK'))
        self.assertEqual(self.state.status(self.t + 3)['screen_diagnostic']['single_frame_research']['status'], 'UNKNOWN')
        self.assertNotIn('1.10', str(self.state.screen_lease))
        self.assertEqual(self.state.status(self.t + 3)['signal'], 'WAIT')

    def test_bounded_visual_candidate_series_and_evidence_are_never_verified_candles(self):
        first = self.send(2)['screen_diagnostic']
        series = first['candidate_series']
        refs = [c['ref'] for c in series['candidates']]
        self.assertEqual((series['status'], series['classification'], series['ordering']),
                         ('UNANCHORED','VISUAL_SLOT_CLAIMS','VISUAL_ONLY_UNVERIFIED'))
        self.assertEqual((series['candidate_count'], series['observation_count']), (2, 1))
        self.assertTrue(all(c['identity'] == c['timestamp'] == c['closure'] == 'UNKNOWN' and c['eligibility'] == 'BLOCK' for c in series['candidates']))
        second = self.send(3, estimate={'open':'1.10', 'high':'1.20', 'low':'1.00', 'close':'1.10'})['screen_diagnostic']
        self.assertEqual([c['ref'] for c in second['candidate_series']['candidates']], refs)
        self.assertEqual([o['frame_id'] for o in second['candidate_series']['observations']], [2,3])
        self.assertEqual(second['single_frame_research']['input_context']['visual_slot_ref'], refs[-1])
        self.assertIsNone(second['single_frame_research']['input_context']['candle_ref'])
        checks = second['research_eligibility']['candidate_validation']
        self.assertEqual((checks['source'], checks['identity'], checks['candle_time'], checks['timeframe'], checks['closure']),
                         ('CLIENT_CLAIM','UNKNOWN','UNKNOWN','UNKNOWN','UNKNOWN'))
        self.assertEqual(checks['ohlc'], 'SCHEMA_CHECKED_UNVERIFIED')
        self.assertEqual(checks['freshness'], 'DELIVERY_AGE_CHECKED_NOT_FEED_FRESHNESS')
        gap = self.send(5)['screen_diagnostic']['candidate_series']
        self.assertNotEqual([c['ref'] for c in gap['candidates']], refs)
        self.assertEqual([o['frame_id'] for o in gap['observations']], [5])
        self.assertNotIn('1.10', str(self.state.screen_lease))

    def test_candidate_series_bounds_and_missing_association_reset(self):
        for i in (2,3):
            result = self.send(i, candidates=128)['screen_diagnostic']['candidate_series']
        self.assertEqual((result['candidate_count'], len(result['candidates']), result['candidates_truncated']), (128, 8, True))
        refs = [c['ref'] for c in result['candidates']]
        old = frame(self.lease, 4, self.t+4, candidates=128); del old['geometry_association']
        self.assertEqual(self.state.screen_frame(old, self.t+4)['screen_diagnostic']['candidate_series']['status'], 'UNKNOWN')
        next_series = self.send(5, candidates=128)['screen_diagnostic']['candidate_series']
        self.assertNotEqual([c['ref'] for c in next_series['candidates']], refs)
        self.assertEqual(len(self.state.screen_lease['tracker'].visual_slots), 128)

    def test_observation_tail_and_maximum_response_remain_bounded(self):
        for i in range(2, 30):
            at = self.t + i / 10
            response = self.state.screen_frame(frame(self.lease, i, at, candidates=128), at)
        series = response['screen_diagnostic']['candidate_series']
        self.assertEqual(series['observation_count'], 28)
        self.assertEqual(len(series['observations']), 16)
        self.assertEqual(series['observations'][0]['frame_id'], 14)
        self.assertLess(len(json.dumps({'status':response}, separators=(',', ':')).encode()), 65536)

    def test_coalescing_gap_resets_and_next_consecutive_reacquires(self):
        self.send(2); self.send(3)
        gap = self.send(5)['screen_diagnostic']['geometry_tracking']
        self.assertEqual((gap['reason'], gap['delivered_samples']), ('DELIVERY_GAP', 1))
        following = self.send(6)['screen_diagnostic']['geometry_tracking']
        self.assertEqual((following['reason'], following['delivered_samples']), ('CONSECUTIVE_CLIENT_CLAIMS', 2))

    def test_invalid_counter_generation_frame_mismatch_or_replay_revokes(self):
        bads = [lambda f: f['geometry_association'].update(samples=7),
                lambda f: f['geometry_association'].update(frame_id=99),
                lambda f: f['geometry_association'].update(capture_generation=4),
                lambda f: f['geometry_association'].update(elapsed_ms=1000),
                lambda f: f.update(candidates=3)]
        for mutate in bads:
            state = State(); state.update(event(self.t), self.t); token = lease(state, self.t)
            state.screen_frame(frame(token, 2, self.t+2), self.t+2)
            bad = frame(token, 3, self.t+3); mutate(bad)
            with self.assertRaises(ValueError): state.screen_frame(bad, self.t+3)
            self.assertEqual(state.status(self.t+3)['screen_diagnostic']['status'], 'UNAVAILABLE')
            with self.assertRaises(ValueError): state.screen_frame(frame(token, 4, self.t+4), self.t+4)
        self.send(2)
        with self.assertRaises(ValueError): self.send(2)

    def test_missing_claim_unsafe_frame_and_segment_switch_reset(self):
        self.send(2); self.send(3)
        legacy = frame(self.lease, 4, self.t+4); del legacy['geometry_association']
        self.assertEqual(self.state.screen_frame(legacy, self.t+4)['screen_diagnostic']['geometry_tracking']['status'], 'UNKNOWN')
        self.assertEqual(self.send(5)['screen_diagnostic']['geometry_tracking']['reason'], 'FIRST_DELIVERED_FRAME')
        self.assertEqual(self.send(6, segment=OTHER, samples=2)['screen_diagnostic']['geometry_tracking']['reason'], 'SEGMENT_OR_CONTEXT_CHANGED')
        unsafe = frame(self.lease, 7, self.t+7, segment=OTHER, samples=3, ocr_status='OCR_UNKNOWN')
        with self.assertRaises(ValueError): self.state.screen_frame(unsafe, self.t+7)

    def test_stale_expiry_restart_switch_and_otc_isolation(self):
        self.send(2); self.send(3)
        self.assertEqual(self.state.status(self.t+10)['screen_diagnostic']['status'], 'UNAVAILABLE')
        self.assertEqual(self.send(11)['screen_diagnostic']['geometry_tracking']['reason'], 'FIRST_DELIVERED_FRAME')
        self.state.update(event(self.t+12, asset='GBP/USD'), self.t+12)
        with self.assertRaises(ValueError): self.send(13)
        new = State(); new.update(event(self.t+12), self.t+12)
        with self.assertRaises(ValueError): new.screen_frame(frame(self.lease, 14, self.t+14), self.t+14)
        self.state.update(event(self.t+13, market='OTC'), self.t+13)
        with self.assertRaises(ValueError): lease(self.state, self.t+13)
        self.assertEqual(self.state.status(self.t+13)['signal'], 'WAIT')

    def test_timeframe_switch_and_gap_cancel_rescan(self):
        session = '12345678-1234-4abc-8def-123456789ab0'
        self.send(2, timeframe_seconds=60, chart_session=session)
        self.state.start_screen_rescan({'lease':self.lease, 'frame_id':2}, self.t+2)
        self.send(4, timeframe_seconds=60, chart_session=session)
        self.assertIsNone(self.state.screen_lease['rescan'])
        with self.assertRaises(ValueError): self.send(5, timeframe_seconds=300, chart_session=session)
        self.assertIsNone(self.state.screen_lease)

    def test_axis_estimate_claim_is_ephemeral_and_never_eligible(self):
        estimate = {'open':'1.20','high':'1.30','low':'1.10','close':'1.25'}
        result = self.send(2, estimate=estimate, estimate_source='OCR_AXIS_UNVERIFIED')
        diagnostic = result['screen_diagnostic']
        self.assertEqual(diagnostic['research_eligibility']['candidate_validation']['scale'], 'OCR_AXIS_CLIENT_CLAIM_UNVERIFIED')
        self.assertEqual(diagnostic['single_frame_research']['input_context']['scale_source_claim'], 'OCR_AXIS_UNVERIFIED')
        self.assertEqual(diagnostic['single_frame_research']['decision'], 'BLOCK')
        for name in ('indicators','zones','pattern_lifecycle','multi_timeframe','history'):
            self.assertEqual(diagnostic['research_eligibility'][name]['status'], 'BLOCK')
        self.assertEqual(result['signal'], 'WAIT')
        self.assertNotIn('1.25', str(self.state.screen_lease))
        self.assertEqual(self.state.status(self.t+2)['screen_diagnostic']['single_frame_research']['status'], 'UNKNOWN')
        for forged in ({'estimate_source':'VERIFIED'}, {'estimate_source':'OCR_AXIS_UNVERIFIED'}, {'estimate_source':None}):
            state = State(); state.update(event(self.t), self.t); token = lease(state, self.t)
            with self.assertRaises(ValueError): state.screen_frame(frame(token, 2, self.t+2, **forged), self.t+2)
            self.assertEqual(state.status(self.t+2)['signal'], 'WAIT')

    def test_screen_stages_stay_blocked_and_client_cannot_forge_trust(self):
        result = self.send(2, estimate={'open':'1.10','high':'1.20','low':'1.00','close':'1.10'})
        stages = result['screen_diagnostic']['research_eligibility']['evidence_stages']
        self.assertEqual(stages['visual_observation'], 'CLIENT_CLAIM')
        self.assertEqual(stages['parsed_candidate'], 'SCHEMA_CHECKED_UNVERIFIED')
        for name in ('validated_candidate', 'independently_supported_candle', 'closed_candle', 'research_eligible_candle'):
            self.assertEqual(stages[name], 'BLOCK')
        for name in ('account_identity', 'instrument_identity', 'timeframe', 'market_time', 'chronology',
                     'ohlc_provenance', 'closure', 'feed_freshness', 'missing_observations'):
            self.assertEqual(stages[name], 'UNKNOWN')
        for forged in ({'verified':True}, {'closure':'CLOSED'}, {'evidence_stages':{'closed_candle':'PASS'}},
                       {'account_context':'REAL'}, {'market_timestamp':self.t}, {'scale':'VERIFIED'}):
            state = State(); state.update(event(self.t), self.t); token = lease(state, self.t)
            with self.assertRaises(ValueError): state.screen_frame(frame(token, 2, self.t+2, **forged), self.t+2)
            self.assertEqual(state.status(self.t+2)['signal'], 'WAIT')
            self.assertEqual(state.status(self.t+2)['screen_diagnostic']['status'], 'UNAVAILABLE')

    def test_malformed_and_unknown_ocr_never_reach_research(self):
        estimate = {'open':'1.10', 'high':'1.20', 'low':'1.00', 'close':'1.10'}
        with patch('backend.local_bridge.candle_patterns') as shapes:
            with self.assertRaises(ValueError): self.send(2, ocr_status='OCR_UNKNOWN', estimate=estimate)
            shapes.assert_not_called()
        e = screen_research_eligibility(3, None, False)
        self.assertEqual((e['source'], e['exploratory_shape'], e['decision']), ('GEOMETRY_ONLY', 'BLOCK', 'BLOCK'))
        self.assertEqual(e['history']['reason'], 'UNVERIFIED_SCREEN_OBSERVATION')


if __name__ == '__main__': unittest.main()
