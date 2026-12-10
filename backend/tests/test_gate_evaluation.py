"""Synthetic rule tests, not verification of a broker source or trading signals."""
import unittest
from backend.critical_gates import DUAL_GATE_IDS
from backend.gate_evaluation import Evidence, RULES, evaluate_gates

POLICY = {'max_evidence_age_seconds': 15, 'max_age_seconds': 5, 'price_tolerance': '.01',
          'minimum_pivots': 2, 'allowed_regimes': ['TREND'], 'minimum_zone_distance': '.05',
          'max_entry_delay_seconds': 3, 'expiry_bars': 1, 'minimum_otc_samples': 30}
OHLC = {'open': '1.0', 'high': '1.2', 'low': '.9', 'close': '1.1'}
RESCAN = {'analysis_frame': 2, 'rescan_frame': 3, 'analysis_revision': 4, 'rescan_revision': 4,
          'current_revision': 4, 'analysis_pair': 'EUR/USD', 'rescan_pair': 'EUR/USD',
          'analysis_market': 'OTC', 'rescan_market': 'OTC', 'analysis_period': 60, 'rescan_period': 60,
          'analysis_candle_id': 'c1', 'rescan_candle_id': 'c1', 'analysis_scale_id': 's1', 'rescan_scale_id': 's1',
          'ocr_rechecked': True, 'candle_rechecked': True, 'time': 999}
CASES = {
    'TARGET_APP_CHART': ({'expected_package':'app.a', 'observed_package':'app.a', 'foreground':True, 'chart_detected':True}, {'foreground':False}),
    'PAIR_VERIFIED': ({'expected_pair':'EUR/USD', 'observed_pair':'EUR/USD'}, {'observed_pair':'GBP/USD'}),
    'TIMEFRAME_VERIFIED': ({'expected_seconds':60, 'observed_seconds':60}, {'observed_seconds':120}),
    'MARKET_CLASSIFICATION': ({'header_type':'NORMAL', 'source_type':'NORMAL'}, {'source_type':'OTC'}),
    'ENGINE_MATCH': ({'market_type':'OTC', 'engine':'OTC'}, {'engine':'REAL'}),
    'SOURCE_QUALITY': ({'authorized':True, 'broker_compatible':True, 'integrity_checked':True}, {'authorized':False}),
    'DATA_FRESHNESS': ({'time':995}, {'time':994}),
    'SCREEN_CURRENT': ({'frame_id':1, 'foreground':True, 'time':999}, {'foreground':False}),
    'EXTRACTION_QUALITY': ({'classification':'VERIFIED', 'clipped':False}, {'clipped':True}),
    'CANDLE_INTEGRITY': ({**OHLC, 'classification':'VERIFIED', 'closure':'CLOSED'}, {'high':'.8'}),
    'MISSING_DATA': ({'period_seconds':60, 'timestamps':[0, 60, 120]}, {'timestamps':[0, 60, 180]}),
    'SOURCE_SCREEN_CONFLICT': ({'source_price':'1', 'screen_price':'1.01'}, {'screen_price':'1.02'}),
    'PATTERN_EVIDENCE': ({'pattern_count':1}, {'pattern_count':0}),
    'PATTERN_CONFIRMATION': ({'pattern_id':'p1', 'confirmation_pattern_id':'p1', 'pattern_time':1, 'confirmation_time':2, 'confirmed':True}, {'confirmation_time':1}),
    'STRUCTURE': ({'confirmed_pivots':2, 'structure_direction':'UP', 'candidate_direction':'UP'}, {'structure_direction':'DOWN'}),
    'REGIME': ({'regime':'TREND'}, {'regime':'RANGE'}),
    'SUPPORT_RESISTANCE_RISK': ({'price':'1', 'zone_low':'1.1', 'zone_high':'1.2', 'candidate_direction':'UP'}, {'price':'1.07'}),
    'REJECTION_BREAKOUT': ({'event':'BREAKOUT', 'confirmed':True, 'event_direction':'UP', 'candidate_direction':'UP'}, {'confirmed':False}),
    'DIRECTIONAL_CONFLICT': ({'candidate_direction':'UP', 'evidence_directions':['UP', 'UP']}, {'evidence_directions':['UP', 'DOWN']}),
    'OPPOSING_ZONE_RISK': ({'price':'1', 'zone_low':'1.1', 'zone_high':'1.2', 'candidate_direction':'UP'}, {'price':'1.07'}),
    'ENTRY_TIMING': ({'signal_time':998, 'expiry_time':1010}, {'signal_time':996}),
    'SIGNAL_FRESHNESS': ({'time':995}, {'time':994}),
    'FINAL_RESCAN': (RESCAN, {'current_revision':5}),
    'FINAL_PRICE_CANDLE_REVALIDATION': ({'analysis_candle_id':'c1', 'rescan_candle_id':'c1', 'analysis_scale_id':'s1', 'rescan_scale_id':'s1', 'analysis_ohlc':OHLC, 'rescan_ohlc':OHLC, 'analysis_classification':'VERIFIED', 'rescan_classification':'VERIFIED', 'closed':True}, {'rescan_scale_id':'s2'}),
    'INVALIDATION': ({'invalidated':False, 'analysis_id':'a1', 'current_analysis_id':'a1'}, {'invalidated':True}),
    'EXPIRY_TIMEFRAME': ({'period_seconds':60, 'signal_time':1000, 'expiry_time':1060}, {'expiry_time':1061}),
    'OTC_CALIBRATION': ({'market_type':'OTC', 'calibration_market':'OTC', 'sample_count':30, 'model_version':'v1', 'calibration_model_version':'v1'}, {'calibration_market':'NORMAL'}),
    'MODEL_ANALYSIS_REVISION': ({'model_version':'v1', 'current_model_version':'v1', 'analysis_revision':2, 'current_revision':2, 'analysis_frame':1, 'current_analysis_frame':1}, {'current_revision':3}),
}


def result(gate_id, values=None, quality='VERIFIED', at=999, policy=POLICY):
    frame_key = {'SCREEN_CURRENT':'frame_id', 'FINAL_RESCAN':'rescan_frame', 'MODEL_ANALYSIS_REVISION':'current_analysis_frame'}.get(gate_id)
    frame = values.get(frame_key, 7) if values is not None and frame_key else 7
    evidence = {} if values is None else {gate_id: Evidence(values, at, quality, 'SYNTHETIC_TEST', frame, 'c1')}
    return {g['id']:g for g in evaluate_gates(evidence, 1000, policy)['gates']}[gate_id]


class GateEvaluationTests(unittest.TestCase):
    def test_contract_has_exactly_existing_28(self):
        self.assertEqual(set(CASES), set(DUAL_GATE_IDS)); self.assertEqual(set(RULES), set(DUAL_GATE_IDS))
        report = evaluate_gates({}, 1000, POLICY)
        self.assertEqual([g['id'] for g in report['gates']], list(DUAL_GATE_IDS))
        self.assertEqual(len(report['blocking_gates']), 28)
        self.assertEqual(report['decision'], 'WAIT')

    def test_even_all_synthetic_passes_never_authorize_direction(self):
        inputs = {}
        for name, (values, _) in CASES.items():
            frame_key = {'SCREEN_CURRENT':'frame_id', 'FINAL_RESCAN':'rescan_frame', 'MODEL_ANALYSIS_REVISION':'current_analysis_frame'}.get(name)
            frame = values.get(frame_key, 7) if frame_key else 7
            inputs[name] = Evidence(values, 999, 'VERIFIED', 'SYNTHETIC_TEST', frame, 'c1')
        report = evaluate_gates(inputs, 1000, POLICY)
        self.assertTrue(all(g['status'] == 'PASS' for g in report['gates']))
        self.assertEqual(report['blocking_gates'], [])
        self.assertEqual(report['decision'], 'WAIT')
        self.assertEqual(report['scope'], 'EVIDENCE_CHECK_ONLY')

    def test_continuity_boundaries_and_no_cross_market_calibration(self):
        base = CASES['MISSING_DATA'][0]
        for stamps in ([0, 60, 60], [0, 120], [60, 0], [1, 61]):
            self.assertEqual(result('MISSING_DATA', {**base, 'timestamps':stamps})['status'], 'FAIL')
        self.assertEqual(result('MISSING_DATA', {**base, 'timestamps':[0]})['status'], 'UNKNOWN')
        positive, _ = CASES['OTC_CALIBRATION']
        self.assertEqual(result('OTC_CALIBRATION', {**positive, 'sample_count':29})['status'], 'FAIL')
        self.assertEqual(result('OTC_CALIBRATION', {**positive, 'calibration_market':'NORMAL'})['status'], 'FAIL')
        self.assertEqual(result('DATA_FRESHNESS', {'time':995}, at=985)['status'], 'PASS')
        self.assertEqual(result('DATA_FRESHNESS', {'time':995}, at=984.999)['status'], 'UNKNOWN')
        self.assertEqual(result('CANDLE_INTEGRITY', {**OHLC, 'classification':'VERIFIED', 'closure':'UNKNOWN'})['status'], 'UNKNOWN')
        self.assertEqual(result('CANDLE_INTEGRITY', {**OHLC, 'classification':'VERIFIED', 'closure':'FORMING'})['status'], 'FAIL')
        self.assertEqual(result('CANDLE_INTEGRITY', {**OHLC, 'classification':'SCREEN_ESTIMATED', 'closure':'CLOSED'})['status'], 'UNKNOWN')
        sample = CASES['FINAL_PRICE_CANDLE_REVALIDATION'][0]
        self.assertEqual(result('FINAL_PRICE_CANDLE_REVALIDATION', {**sample, 'rescan_classification':'SCREEN_ESTIMATED'})['status'], 'UNKNOWN')
        ev = Evidence(CASES['CANDLE_INTEGRITY'][0], 999, 'VERIFIED', 'SCREEN_ESTIMATED', 1, 'c1')
        report = evaluate_gates({'CANDLE_INTEGRITY':ev}, 1000, POLICY)
        self.assertEqual(next(g for g in report['gates'] if g['id'] == 'CANDLE_INTEGRITY')['status'], 'UNKNOWN')

    def test_final_checks_require_bound_candle_and_fresh_frame(self):
        for name in ('FINAL_RESCAN', 'FINAL_PRICE_CANDLE_REVALIDATION'):
            values = CASES[name][0]
            frame = values.get('rescan_frame', 7)
            for candle_ref in (None, 'other'):
                item = Evidence(values, 999, 'VERIFIED', 'SYNTHETIC_TEST', frame, candle_ref)
                report = evaluate_gates({name:item}, 1000, POLICY)
                self.assertEqual(next(g for g in report['gates'] if g['id'] == name)['status'], 'UNKNOWN')
                self.assertEqual(report['decision'], 'WAIT')
            self.assertEqual(result(name, values, at=984)['status'], 'UNKNOWN')
        rescan = CASES['FINAL_RESCAN'][0]
        for changes in ({'analysis_frame':3}, {'rescan_frame':1}, {'time':994},
                        {'rescan_period':300}, {'rescan_candle_id':'other'},
                        {'rescan_scale_id':'other'}, {'ocr_rechecked':False}, {'candle_rechecked':False}):
            self.assertNotEqual(result('FINAL_RESCAN', {**rescan, **changes})['status'], 'PASS')

    def test_na_requires_verified_normal_and_still_blocks(self):
        v = {'market_type':'NORMAL'}
        self.assertEqual(result('OTC_CALIBRATION', v)['status'], 'NOT_APPLICABLE')
        self.assertEqual(result('OTC_CALIBRATION', v, 'UNVERIFIED')['status'], 'UNKNOWN')
        report = evaluate_gates({'OTC_CALIBRATION':Evidence(v, 999, 'VERIFIED', 'SYNTHETIC')}, 1000, POLICY)
        self.assertIn('OTC_CALIBRATION', report['blocking_gates'])
        self.assertEqual(report['decision'], 'WAIT')

    def test_bad_timestamps_policy_and_scale_cannot_pass(self):
        positive, _ = CASES['DATA_FRESHNESS']
        self.assertEqual(result('DATA_FRESHNESS', {**positive, 'time':1001})['status'], 'FAIL')
        self.assertEqual(result('DATA_FRESHNESS', positive, at=984)['status'], 'UNKNOWN')
        self.assertEqual(result('DATA_FRESHNESS', positive, at=1001)['status'], 'UNKNOWN')
        self.assertEqual(result('EXTRACTION_QUALITY', {'classification':'SCREEN_ESTIMATED'})['status'], 'UNKNOWN')
        positive, _ = CASES['FINAL_RESCAN']
        self.assertEqual(result('FINAL_RESCAN', {**positive, 'rescan_frame':2})['status'], 'FAIL')
        self.assertEqual(result('FINAL_RESCAN', {**positive, 'rescan_market':'NORMAL'})['status'], 'FAIL')
        report = evaluate_gates({'FINAL_RESCAN':Evidence(positive, 999, 'VERIFIED', 'SYNTHETIC', 42, 'c1')}, 1000, POLICY)
        self.assertEqual(next(g for g in report['gates'] if g['id'] == 'FINAL_RESCAN')['status'], 'UNKNOWN')
        positive, _ = CASES['FINAL_PRICE_CANDLE_REVALIDATION']
        self.assertEqual(result('FINAL_PRICE_CANDLE_REVALIDATION', {**positive, 'rescan_ohlc':{**OHLC, 'high':'1.22'}})['status'], 'FAIL')
        self.assertEqual(result('SOURCE_SCREEN_CONFLICT', CASES['SOURCE_SCREEN_CONFLICT'][0], policy={k:v for k,v in POLICY.items() if k != 'price_tolerance'})['status'], 'UNKNOWN')
        with self.assertRaises(ValueError): evaluate_gates({'invented':None}, 1000, POLICY)
        with self.assertRaises(ValueError): evaluate_gates({}, float('nan'), POLICY)


def gate_test(gate_id):
    def test(self):
        positive, change = CASES[gate_id]
        passed = result(gate_id, positive)
        self.assertEqual(passed['status'], 'PASS', passed)
        self.assertEqual(passed['evidence_source'], 'SYNTHETIC_TEST')
        self.assertIsInstance(passed['source_frame_id'], int)
        self.assertEqual(passed['source_candle_ref'], 'c1')
        self.assertEqual(result(gate_id, {**positive, **change})['status'], 'FAIL')
        self.assertEqual(result(gate_id, positive, 'UNVERIFIED')['status'], 'UNKNOWN')
        self.assertEqual(result(gate_id, positive, at=984)['status'], 'UNKNOWN')
        self.assertEqual(result(gate_id, {})['status'], 'UNKNOWN')
        self.assertEqual(result(gate_id)['status'], 'UNKNOWN')
    return test


for name in DUAL_GATE_IDS:
    setattr(GateEvaluationTests, 'test_gate_' + name.lower(), gate_test(name))

if __name__ == '__main__':
    unittest.main()
