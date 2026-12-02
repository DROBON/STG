"""Causal hypotheses from unverified imported rows; never broker signals."""
import unittest
from backend.dual_market_research import analyze_research_csv
from backend.pattern_research_lifecycle import directional_hypotheses, _DIRECTIONAL, _FORMATION_LENGTH
from pathlib import Path
import tempfile
import time
from backend.pattern_history import PatternHistory

ROWS = [
    '2026-01-01T00:00:00Z,1.2,1.3,.9,1.0',
    '2026-01-01T00:01:00Z,.95,1.4,.9,1.3',
    '2026-01-01T00:02:00Z,1.3,1.6,1.2,1.5',
    '2026-01-01T00:03:00Z,1.5,1.6,1.39,1.5',
    '2026-01-01T00:04:00Z,1.5,1.6,1.39,1.5',
    '2026-01-01T00:05:00Z,1.5,1.6,1.45,1.5',
    '2026-01-01T00:06:00Z,1.5,1.6,1.45,1.5',
]


def replay(rows, account='DEMO'):
    return analyze_research_csv('datetime,open,high,low,close\n' + '\n'.join(rows) + '\n',
        'EUR/USD', 'NORMAL', 60, '2026-01-02T00:00:00Z', account_context=account)


def target(report):
    return next(x for x in report['directional_pattern_hypotheses'] if x['name'] == 'BULLISH_ENGULFING')


class DirectionalPatternLifecycleTests(unittest.TestCase):
    def test_prefix_causality_followthrough_retest_dedup_expiry(self):
        prefix = target(replay(ROWS[:4])); full = target(replay(ROWS))
        self.assertEqual(full['formation_row_refs'], [2, 3])
        self.assertEqual((full['formation_low'], full['formation_high']), ('0.9', '1.4'))
        self.assertEqual(prefix['id'], full['id'])
        self.assertEqual(prefix['events'], full['events'][:len(prefix['events'])])
        self.assertEqual([e['state'] for e in full['events']],
                         ['CREATED','FOLLOW_THROUGH_HYPOTHESIS','RETEST_HYPOTHESIS','EXPIRED'])
        self.assertEqual([e['row_ref'] for e in full['events']], [3,4,5,8])
        self.assertEqual((full['status'], full['confirmation'], full['probability'], full['decision']),
                         ('EXPIRED','UNCONFIRMED',None,'BLOCK'))
        self.assertTrue(all(len(e['input_prefix_sha256']) == 64 for e in full['events']))
        self.assertNotEqual(full['id'], target(replay(ROWS, 'REAL'))['id'])

    def test_opposite_close_and_gap_never_confirm(self):
        adverse = ROWS[:2] + ['2026-01-01T00:02:00Z,1,.95,.7,.8']
        # Keep candle relationships valid for the deliberate adverse close.
        adverse[-1] = '2026-01-01T00:02:00Z,.9,1,.7,.8'
        result = target(replay(adverse))
        self.assertEqual([e['state'] for e in result['events']], ['CREATED','INVALIDATED'])
        self.assertEqual(result['status'], 'INVALIDATED')
        gap = ROWS[:2] + [r.replace('00:02:00', '00:03:00') for r in ROWS[2:3]]
        result = target(replay(gap))
        self.assertEqual(result['status'], 'UNRESOLVED')
        self.assertEqual([e['state'] for e in result['events']], ['CREATED'])
        self.assertEqual(replay(ROWS)['signal'], 'BLOCK')

    def test_downward_formation_opposing_context_and_gap(self):
        def cycle(i, low, high, close, names=()):
            return {'cycle':'ANALYZED', 'timestamp':f'2026-01-01T00:0{i}:00+00:00', 'row':i+2,
                    'microstructure':{'open':close, 'low':low, 'high':high, 'close':close},
                    'patterns':[{'name':name} for name in names]}
        bars = [cycle(0, '0.8','2.0','1.0'),
                cycle(1, '1.0','1.5','1.2', ['BEARISH_ENGULFING', 'BULLISH_ENGULFING']),
                cycle(2, '0.6','1.0','0.7'), cycle(3, '0.6','0.9','0.7'),
                cycle(4, '0.6','0.7','0.65'), cycle(5, '0.6','0.9','0.7')]
        out = directional_hypotheses(bars, account='DEMO', asset='EUR/USD', period=60)
        down, up = out
        self.assertEqual((down['formation_low'], down['formation_high']), ('0.8','2.0'))
        self.assertEqual([e['state'] for e in down['events']],
                         ['CREATED','FOLLOW_THROUGH_HYPOTHESIS','RETEST_HYPOTHESIS','RETEST_HYPOTHESIS'])
        self.assertEqual(up['status'], 'INVALIDATED')
        skipped = bars[:2] + [{'cycle':'INVALID'}] + bars[2:]
        self.assertEqual(directional_hypotheses(skipped, account='DEMO', asset='EUR/USD', period=60)[0]['events'][0]['state'], 'CREATED')
        self.assertEqual(len(directional_hypotheses(skipped, account='DEMO', asset='EUR/USD', period=60)[0]['events']), 1)
        self.assertEqual(set(_FORMATION_LENGTH), set(_DIRECTIONAL))
        self.assertEqual(_FORMATION_LENGTH['RISING_THREE_METHODS_SHAPE'], 5)
        self.assertEqual(_FORMATION_LENGTH['MORNING_STAR_SHAPE'], 3)

    def test_five_bar_formation_and_every_prefix(self):
        bars = []
        for i in range(7):
            bars.append({'cycle':'ANALYZED', 'timestamp':f'2026-01-01T00:0{i}:00+00:00', 'row':i+2,
                         'microstructure':{'open':'1', 'low':'.5' if i == 0 else '.9',
                                           'high':'2' if i == 1 else '1.2', 'close':'1'},
                         'patterns':[{'name':'RISING_THREE_METHODS_SHAPE'}] if i == 4 else []})
        def analyze(items):
            return directional_hypotheses(items, account='DEMO', asset='EUR/USD', period=60)
        full = analyze(bars)[0]
        self.assertEqual(full['formation_row_refs'], [2, 3, 4, 5, 6])
        self.assertEqual((full['formation_low'], full['formation_high']), ('0.5', '2'))
        for end in range(5, len(bars)+1):
            prefix = analyze(bars[:end])[0]
            self.assertEqual(prefix['id'], full['id'])
            self.assertEqual(prefix['events'], full['events'][:len(prefix['events'])])
        self.assertEqual(analyze(bars[:2] + [{'cycle':'MISSED'}] + bars[2:]), [])

    def test_replay_does_not_persist_or_enable_live_signal(self):
        result = replay(ROWS)
        with tempfile.TemporaryDirectory() as directory:
            history = PatternHistory(Path(directory) / 'patterns.sqlite3')
            history.record_research({**result, 'account_context':'DEMO'}, time.time())
            saved = history.recent('DEMO', 100)
            self.assertTrue(saved)
            self.assertTrue(all(r['classification'] == 'HISTORICAL_UNVERIFIED_SHAPE_LIFECYCLE' for r in saved))
            self.assertTrue(set(r['id'] for r in saved).isdisjoint(r['id'] for r in result['directional_pattern_hypotheses']))
        self.assertEqual(result['signal'], 'BLOCK')
        self.assertTrue(all(c['decision'] == 'BLOCK' for c in result['cycles']))
        self.assertNotIn('directional_pattern_hypotheses', analyze_research_csv(
            'datetime,open,high,low,close\n' + '\n'.join(ROWS) + '\n',
            'EUR/USD', 'NORMAL', 60, '2026-01-02T00:00:00Z'))


if __name__ == '__main__': unittest.main()
