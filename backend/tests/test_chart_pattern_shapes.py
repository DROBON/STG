"""Synthetic geometric fixtures; these do not validate live trading patterns."""
import datetime as dt
from decimal import Decimal
import unittest

from backend.candle_intelligence import chart_pattern_shapes
from backend.tests.test_candle_intelligence import analyze, row

BASE = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)


def bar(i, o='5', h='5.5', l='4.5', c='5'):
    return {'t': BASE + dt.timedelta(minutes=i), **{k: Decimal(v) for k, v in zip(('o','h','l','c'), (o,h,l,c))}}


def pivots(kinds, values):
    return [{'kind':'SWING_' + kind, 'price':str(value),
             'pivot_at':(BASE + dt.timedelta(minutes=2+i*4)).isoformat(),
             'confirmed_at':(BASE + dt.timedelta(minutes=4+i*4)).isoformat()}
            for i, (kind, value) in enumerate(zip(kinds, values))]


class ChartPatternShapeTests(unittest.TestCase):
    def test_delayed_double_top_integrated_and_prefix_stable(self):
        highs = [2,3,5,3,2,2,2,3,5,3,2,2,2]
        rows = [row(i, str(v-.5), str(v), str(.5 if i == 5 else v-1), str(v-.5)) for i,v in enumerate(highs)]
        result = analyze(rows)
        self.assertFalse(result['cycles'][10]['chart_pattern_shapes'])
        shape = result['cycles'][11]['chart_pattern_shapes'][0]
        self.assertEqual(shape['name'], 'DOUBLE_TOP_SHAPE')
        self.assertFalse(shape['directional_signal'])
        self.assertEqual(shape['confirmation'], 'UNCONFIRMED')
        self.assertLess(shape['pivot_confirmed_at'][-1], result['cycles'][11]['timestamp'])
        self.assertEqual(analyze(rows[:12])['cycles'], result['cycles'][:12])
        self.assertEqual(result['signal'], 'BLOCK')
        # A gap resets all history and cannot retain a pattern from before it.
        broken = analyze(rows[:11] + [row(12,'2','2.2','1.8','2')])
        self.assertEqual(broken['cycles'][-1]['chart_pattern_shapes'], [])

    def test_double_bottom_and_head_shoulders_with_negative_controls(self):
        history = [bar(i) for i in range(25)]
        for kinds, values, expected in [
            (['LOW','HIGH','LOW'], [3,6,3], 'DOUBLE_BOTTOM_SHAPE'),
            (['HIGH','LOW','HIGH','LOW','HIGH'], [6,4,7,4,6], 'HEAD_AND_SHOULDERS_TOP_SHAPE'),
            (['LOW','HIGH','LOW','HIGH','LOW'], [4,6,3,6,4], 'INVERSE_HEAD_AND_SHOULDERS_SHAPE'),
        ]:
            with self.subTest(expected=expected):
                shapes = chart_pattern_shapes(history, pivots(kinds, values))
                self.assertIn(expected, [x['name'] for x in shapes])
                self.assertTrue(all(x['classification'] == 'UNVERIFIED_HISTORICAL_SHAPE' and not x['directional_signal'] for x in shapes))
        broken = pivots(['HIGH','LOW','HIGH','LOW','HIGH'], [6,4,6.1,4,6])
        self.assertNotIn('HEAD_AND_SHOULDERS_TOP_SHAPE', [x['name'] for x in chart_pattern_shapes(history, broken)])
        duplicate = pivots(['HIGH','LOW','HIGH'], [6,3,6]); duplicate[-1]['pivot_at'] = duplicate[-2]['pivot_at']
        self.assertEqual(chart_pattern_shapes(history, duplicate), [])
        future = pivots(['HIGH','LOW','HIGH'], [6,3,6]); future[-1]['confirmed_at'] = history[-1]['t'].isoformat()
        self.assertEqual(chart_pattern_shapes(history, future), [])
        self.assertEqual(chart_pattern_shapes(history[-2:], pivots(['HIGH','LOW','HIGH'], [6,3,6])), [])

    def test_flag_and_pennant_are_distinct_unconfirmed_shapes(self):
        pole = [bar(i, str(10+i), str(11.1+i), str(9.9+i), str(11+i)) for i in range(4)]
        flag = [bar(4+i, '14', str(15-i*.1), str(13-i*.1), '14') for i in range(5)]
        pennant = [bar(4+i, '14', str(15-i*.1), str(13+i*.1), '14') for i in range(5)]
        self.assertIn('FLAG_CONSOLIDATION_SHAPE', [x['name'] for x in chart_pattern_shapes(pole+flag, [])])
        self.assertIn('PENNANT_CONSOLIDATION_SHAPE', [x['name'] for x in chart_pattern_shapes(pole+pennant, [])])
        self.assertEqual(chart_pattern_shapes([bar(i) for i in range(9)], []), [])


if __name__ == '__main__': unittest.main()
