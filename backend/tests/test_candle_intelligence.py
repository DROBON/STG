"""Synthetic fixtures are tests only, never live data or performance evidence."""
import csv
import datetime as dt
import io
from decimal import Decimal
import unittest
from backend.candle_intelligence import analyze_csv, micro, patterns, structure_context, causal_price_context

BASE = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)

def csv_rows(rows):
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(['datetime','open','high','low','close'])
    writer.writerows(rows)
    return buf.getvalue()


def row(i, o='1', h='1.4', l='.9', c='1.3'):
    return ((BASE + dt.timedelta(minutes=i)).isoformat(), o, h, l, c)


def analyze(rows, cutoff='2026-01-02T00:00:00+00:00', kind='NORMAL'):
    return analyze_csv(csv_rows(rows), 'EUR/USD', kind, 60, cutoff)


class CandleIntelligenceTests(unittest.TestCase):
    def test_microstructure_zero_range_and_precision(self):
        c = {'o':Decimal('1'), 'h':Decimal('1.5'), 'l':Decimal('.5'), 'c':Decimal('1.25')}
        d = micro(c, [])
        self.assertEqual(d['body'], '0.25')
        self.assertEqual(d['upper_wick'], '0.25')
        self.assertEqual(d['lower_wick'], '0.5')
        self.assertEqual(Decimal(d['body_range_ratio']), Decimal('.25'))
        self.assertEqual(Decimal(d['close_location']), Decimal('.75'))
        flat = {'o':Decimal('1'), 'h':Decimal('1'), 'l':Decimal('1'), 'c':Decimal('1')}
        self.assertIsNone(micro(flat, [])['close_location'])
        self.assertEqual(patterns(flat, []), [])

    def test_patterns_are_descriptions_not_signals(self):
        result = analyze([row(0, '1.2','1.3','.9','1.0'), row(1, '.95','1.4','.9','1.3')])
        found = result['cycles'][-1]['patterns']
        self.assertIn('BULLISH_ENGULFING', [p['name'] for p in found])
        self.assertTrue(all(p['confirmation'] == 'UNCONFIRMED' and not p['directional_signal'] for p in found))
        self.assertEqual(result['signal'], 'BLOCK')
        self.assertEqual(result['cycles'][-1]['gates'][0]['status'], 'UNKNOWN')

    def test_flat_prior_median_never_passes_abnormal_range_gate(self):
        rows = [row(i, '1', '1', '1', '1') for i in range(12)] + [row(12)]
        result = analyze(rows)
        gate = {g['id']: g['status'] for g in result['cycles'][-1]['gates']}
        self.assertEqual(gate['ABNORMAL_RANGE'], 'UNKNOWN')
        self.assertIsNone(result['cycles'][-1]['microstructure']['abnormal_range'])
        self.assertEqual(result['signal'], 'BLOCK')

    def test_abnormal_baseline_requires_ten_prior_nonzero_ranges(self):
        initial = [row(i, '1', '1.1', '.9', '1') for i in range(10)]
        result = analyze(initial + [row(10, '1', '2', '.5', '1')])
        prior_gate = {g['id']: g['status'] for g in result['cycles'][9]['gates']}
        last_gate = {g['id']: g['status'] for g in result['cycles'][10]['gates']}
        self.assertEqual(prior_gate['ABNORMAL_RANGE'], 'UNKNOWN')
        self.assertEqual(last_gate['ABNORMAL_RANGE'], 'FAIL')
        self.assertTrue(result['cycles'][10]['microstructure']['abnormal_range'])
        normal = analyze(initial + [row(10, '1', '1.1', '.9', '1')])
        self.assertEqual({g['id']:g['status'] for g in normal['cycles'][10]['gates']}['ABNORMAL_RANGE'], 'PASS')
        self.assertEqual(normal['signal'], 'BLOCK')

    def test_next_bar_pattern_followup_is_causal_unverified_and_gap_bounded(self):
        first = [row(0, '1.2','1.3','.9','1.0'), row(1, '.95','1.4','.9','1.3')]
        baseline = analyze(first)['cycles']
        self.assertIn('BULLISH_ENGULFING', [p['name'] for p in baseline[-1]['patterns']])
        continued = analyze(first + [row(2, '1.3','1.6','1.2','1.5')])
        self.assertEqual(continued['cycles'][:2], baseline)
        followup = next(x for x in continued['cycles'][-1]['pattern_followup'] if x['pattern'] == 'BULLISH_ENGULFING')
        self.assertEqual(followup['state'], 'FOLLOW_THROUGH_SHAPE')
        self.assertEqual(followup['classification'], 'UNVERIFIED_HEURISTIC')
        self.assertFalse(followup['directional_signal']); self.assertEqual(continued['signal'], 'BLOCK')
        opposing = analyze(first + [row(2, '1.0','1.1','.7','.8')])
        self.assertEqual(next(x for x in opposing['cycles'][-1]['pattern_followup'] if x['pattern'] == 'BULLISH_ENGULFING')['state'], 'OPPOSING_CROSS_SHAPE')
        unresolved = analyze(first + [row(2, '1.1','1.3','1.0','1.2')])
        self.assertEqual(next(x for x in unresolved['cycles'][-1]['pattern_followup'] if x['pattern'] == 'BULLISH_ENGULFING')['state'], 'UNRESOLVED')
        gap = analyze(first + [row(3, '1.3','1.6','1.2','1.5')])
        self.assertEqual(gap['cycles'][-1]['pattern_followup'], [])
        self.assertEqual(gap['signal'], 'BLOCK')

    def test_pattern_boundaries_and_no_direction_from_shapes(self):
        cases = [
            ([row(0,'1','1.1','0.4','1.02')], 'HAMMER_OR_BULLISH_PIN_SHAPE'),
            ([row(0,'1','1.6','0.9','1.02')], 'SHOOTING_STAR_OR_BEARISH_PIN_SHAPE'),
            ([row(0,'1','1.5','0.5','1')], 'LONG_LEGGED_DOJI'),
            ([row(0,'1','1.5','1','1.5')], 'BULLISH_MARUBOZU'),
            ([row(0,'1.3','1.4','0.9','1'), row(1,'0.8','1.4','0.7','1.2')], 'PIERCING_LINE'),
            ([row(0,'1','1.4','0.9','1.3'), row(1,'1.5','1.6','0.9','1.1')], 'DARK_CLOUD_COVER'),
            ([row(0,'1','1.3','.9','1.2'), row(1,'1.1','1.2','1.0','1.15')], 'INSIDE_BAR'),
        ]
        for rows, expected in cases:
            with self.subTest(pattern=expected):
                result = analyze(rows)
                found = result['cycles'][-1]['patterns']
                self.assertIn(expected, [p['name'] for p in found])
                self.assertTrue(all(not p['directional_signal'] for p in found))
                self.assertEqual(result['signal'], 'BLOCK')
        no_pin = analyze([row(0, '1','1.2','.8','1.15')])
        self.assertNotIn('HAMMER_OR_BULLISH_PIN_SHAPE', [p['name'] for p in no_pin['cycles'][0]['patterns']])

    def test_multicandle_patterns_are_unconfirmed_and_prior_only(self):
        examples = [
            ([row(0,'1.3','1.4','.9','1'), row(1,'1.05','1.2','1.01','1.15'), row(2,'1.1','1.5','1.0','1.4')], 'THREE_INSIDE_UP_SHAPE'),
            ([row(0,'1.3','1.4','.9','1'), row(1,'.9','.95','.85','.9'), row(2,'.9','1.3','.85','1.2')], 'MORNING_DOJI_STAR_SHAPE'),
            ([row(0,'1','1.5','.9','1.4'), row(1,'1.3','1.35','1.1','1.2'), row(2,'1.3','1.35','1.1','1.2'), row(3,'1.3','1.35','1.1','1.2'), row(4,'1.2','1.7','1.1','1.6')], 'RISING_THREE_METHODS_SHAPE'),
        ]
        for rows, pattern in examples:
            with self.subTest(pattern=pattern):
                output = analyze(rows)
                matches = [p for p in output['cycles'][-1]['patterns'] if p['name'] == pattern]
                self.assertEqual(len(matches), 1)
                self.assertFalse(matches[0]['directional_signal'])
                self.assertEqual(matches[0]['confirmation'], 'UNCONFIRMED')
                self.assertEqual(output['signal'], 'BLOCK')

    def test_gaps_duplicate_invalid_and_future_are_accounted(self):
        result = analyze([row(0), row(2), row(2), row(3, '1','0.5','.9','1.1'), row(5)],
                         cutoff='2026-01-01T00:05:00+00:00')
        self.assertEqual(result['submitted_rows'], 5)
        self.assertEqual(result['counts'], {'ANALYZED':2,'MISSED':2,'INCOMPLETE':1,'INVALID':2})
        self.assertTrue(all(c['decision'] == 'BLOCK' for c in result['cycles']))
        self.assertNotIn('microstructure', result['cycles'][1])

    def test_invalid_data_and_otc_never_authorize(self):
        with self.assertRaisesRegex(ValueError, 'OTC_MARKET_BLOCKED'):
            analyze([row(0)], kind='OTC')
        for value in ('-1', 'nan', 'inf', ''):
            data = analyze([row(0, value)])
            self.assertEqual(data['counts']['INVALID'], 1)
            self.assertEqual(data['signal'], 'BLOCK')
        with self.assertRaisesRegex(ValueError, 'MARKET_NOT_VERIFIED'):
            analyze_csv(csv_rows([row(0)]), 'EUR/USD', 'UNKNOWN', 60)

    def test_future_candles_cannot_change_earlier_analysis(self):
        first = [row(i, str(1+i*.01), str(1.2+i*.01), str(.9+i*.01), str(1.1+i*.01)) for i in range(8)]
        before = analyze(first)['cycles'][:6]
        later = first[:6] + [row(6,'2','2.2','1.9','2.1'), row(7,'2','2.2','1.9','2.1')]
        self.assertEqual(before, analyze(later)['cycles'][:6])

    def test_swing_is_not_known_until_two_bars_after_pivot(self):
        rs = [row(0, '1','1.2','.9','1.1'), row(1,'1','1.3','.9','1.1'),
              row(2,'1','1.8','.9','1.1'), row(3,'1','1.4','.9','1.1'), row(4,'1','1.3','.9','1.1')]
        cycles = analyze(rs)['cycles']
        self.assertTrue(all(not c['confirmed_swings'] for c in cycles[:4]))
        swing = cycles[4]['confirmed_swings'][0]
        self.assertEqual(swing['kind'], 'SWING_HIGH')
        self.assertEqual(swing['confirmation_delay_bars'], 2)
        self.assertEqual(swing['confirmed_at'], cycles[4]['timestamp'])

    def test_gap_blocks_sequence_integrity_without_lookahead(self):
        result = analyze([row(0), row(2)])
        first = {g['id']:g['status'] for g in result['cycles'][0]['gates']}
        later = {g['id']:g['status'] for g in result['cycles'][-1]['gates']}
        self.assertEqual(first['SEQUENCE_INTEGRITY'], 'PASS')
        self.assertEqual(later['SEQUENCE_INTEGRITY'], 'FAIL')
        self.assertEqual(later['OTC_EXCLUSION'], 'UNKNOWN')
        self.assertEqual(result['signal'], 'BLOCK')

    def test_identity_claim_mismatch_and_size_limits(self):
        csv_text = 'datetime,open,high,low,close,asset,market_type,timeframe_seconds\n2026-01-01T00:00:00Z,1,2,0.5,1,GBP/USD,NORMAL,60\n'
        result = analyze_csv(csv_text, 'EUR/USD', 'NORMAL', 60, '2026-01-02T00:00:00Z')
        self.assertEqual(result['counts']['INVALID'], 1)
        self.assertEqual(result['cycles'][0]['reason'], 'row market identity mismatch')
        with self.assertRaisesRegex(ValueError, '1 to 500'):
            analyze([row(i) for i in range(501)])
        with self.assertRaisesRegex(ValueError, 'too many expected cycles'):
            analyze([row(0), ((BASE + dt.timedelta(minutes=2001)).isoformat(), '1','2','.5','1')])

    def test_structure_and_wick_breakout_are_not_confirmation(self):
        swings = [{'kind':'SWING_HIGH','price':'2'}, {'kind':'SWING_HIGH','price':'3'},
                  {'kind':'SWING_LOW','price':'1'}, {'kind':'SWING_LOW','price':'1.5'}]
        prev = {'o':Decimal('2'), 'h':Decimal('2.9'), 'l':Decimal('1.9'), 'c':Decimal('2.5')}
        wick = {'o':Decimal('2.5'), 'h':Decimal('3.2'), 'l':Decimal('2.3'), 'c':Decimal('2.8')}
        out = structure_context([prev, wick], swings)
        self.assertEqual(out['structure'], 'UP_STRUCTURE')
        self.assertEqual(out['breakout_observations'], ['WICK_ABOVE_HIGH_WITHOUT_CLOSE'])
        closed = dict(wick, c=Decimal('3.1'))
        out = structure_context([prev, closed], swings)
        self.assertEqual(out['breakout_observations'], ['CLOSE_ABOVE_CONFIRMED_HIGH'])
        self.assertIn('not verified zones', out['note'])

    def test_zone_relations_are_causal_unverified_shapes_not_signal_authority(self):
        pivots = [{'kind':'SWING_HIGH','price':'3'}, {'kind':'SWING_LOW','price':'1'}]
        def bar(o, h, l, c): return {k:Decimal(v) for k,v in zip(('o','h','l','c'), (o,h,l,c))}
        previous = bar('2.5','2.9','2.2','2.8')
        crossed = bar('2.8','3.2','2.7','3.1')
        zones = causal_price_context([previous, crossed], pivots)['zones']
        resistance = next(z for z in zones if z['kind'] == 'RESISTANCE')
        self.assertEqual(resistance['current_relation'], 'CLOSE_CROSSED_ABOVE')
        self.assertEqual(resistance['confirmation'], 'UNVERIFIED')
        retest = causal_price_context([bar('3.1','3.3','2.9','3.2'), bar('3.2','3.4','2.9','3.1')], pivots)
        self.assertEqual(next(z for z in retest['zones'] if z['kind'] == 'RESISTANCE')['current_relation'], 'RETEST_FROM_ABOVE_SHAPE')
        below = causal_price_context([bar('1.3','1.4','1.0','1.2'), bar('1.2','1.3','.7','.8')], pivots)
        self.assertEqual(next(z for z in below['zones'] if z['kind'] == 'SUPPORT')['current_relation'], 'CLOSE_CROSSED_BELOW')
        self.assertTrue(all(z['status'] == 'UNVERIFIED_HEURISTIC' for z in zones))

    def test_causal_break_and_rejection_shapes_use_only_previously_confirmed_swings(self):
        swings = [{'kind':'SWING_HIGH','price':'2'}, {'kind':'SWING_HIGH','price':'3'},
                  {'kind':'SWING_LOW','price':'1'}, {'kind':'SWING_LOW','price':'1.5'}]
        previous = {'o':Decimal('2.3'), 'h':Decimal('2.9'), 'l':Decimal('2.0'), 'c':Decimal('2.5')}
        breakout = {'o':Decimal('2.5'), 'h':Decimal('3.4'), 'l':Decimal('2.4'), 'c':Decimal('3.2')}
        result = causal_price_context([previous, breakout], swings)
        self.assertEqual(result['structure_before'], 'UP_STRUCTURE')
        self.assertIn('BOS_SHAPE', [e['kind'] for e in result['events']])
        self.assertTrue(all(e['confirmation'] == 'UNCONFIRMED' for e in result['events']))
        rejection = dict(breakout, c=Decimal('2.8'))
        self.assertIn('WICK_REJECTION_SHAPE', [e['kind'] for e in causal_price_context([previous, rejection], swings)['events']])
        failed = {'o':Decimal('3.2'), 'h':Decimal('3.3'), 'l':Decimal('2.7'), 'c':Decimal('2.8')}
        self.assertIn('FAILED_BREAK_SHAPE', [e['kind'] for e in causal_price_context([breakout, failed], swings)['events']])
        reverse_swings = [{'kind':'SWING_HIGH','price':'4'}, {'kind':'SWING_HIGH','price':'3'},
                          {'kind':'SWING_LOW','price':'2'}, {'kind':'SWING_LOW','price':'1.5'}]
        self.assertIn('CHOCH_SHAPE', [e['kind'] for e in causal_price_context([previous, breakout], reverse_swings)['events']])
        self.assertFalse(causal_price_context([previous, breakout], [])['events'])

    def test_causal_zones_and_flat_range_remain_descriptive(self):
        candle = {'o':Decimal('1'), 'h':Decimal('1.4'), 'l':Decimal('.8'), 'c':Decimal('1.2')}
        swings = [{'kind':'SWING_HIGH','price':'1.3'}, {'kind':'SWING_HIGH','price':'1.4'},
                  {'kind':'SWING_LOW','price':'.8'}]
        result = causal_price_context([candle, candle], swings)
        self.assertEqual(result['status'], 'AVAILABLE_UNVERIFIED')
        zone = next(z for z in result['zones'] if z['kind'] == 'RESISTANCE')
        self.assertEqual(zone['pivot_count'], 2)
        self.assertTrue(zone['current_range_intersects'])
        flat = {'o':Decimal('1'), 'h':Decimal('1'), 'l':Decimal('1'), 'c':Decimal('1')}
        self.assertEqual(causal_price_context([flat] * 13, swings)['zones'], [])
        self.assertEqual(causal_price_context([flat] * 13, swings)['range_regime'], 'UNKNOWN')

    def test_invalid_rows_clear_sequence_and_incomplete_gaps_not_called_missed(self):
        result = analyze([row(0), row(2, '1','0.5','.9','1.1'), row(3)], cutoff='2026-01-01T00:01:00Z')
        self.assertEqual(result['counts']['MISSED'], 0)
        self.assertEqual(result['counts']['INCOMPLETE'], 2)
        self.assertEqual(result['counts']['INVALID'], 1)
        self.assertEqual(result['cycles'][2]['timestamp'], row(2)[0])


if __name__ == '__main__': unittest.main()
