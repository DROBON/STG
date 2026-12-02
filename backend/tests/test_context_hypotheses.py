"""Synthetic causal context fixtures, not verified predictions or trades."""
import copy
import unittest
from backend.early_research import historical_context_hypotheses
from backend.tests.test_early_research import run


def cycle(histogram, *, regime='INSUFFICIENT', names=(), events=(), zones=()):
    return {'market_research':{'technical':{'macd':None if histogram is None else {'histogram':histogram}}},
            'patterns':[{'name':x} for x in names], 'context':{'regime':regime},
            'causal_context':{'events':[{'kind':x} for x in events], 'zones':[{'current_relation':x} for x in zones]}}


class ContextHypothesesTests(unittest.TestCase):
    def test_categories_and_missing_timeframe_are_unconfirmed(self):
        prev = cycle(-1)
        current = cycle(.1, regime='CHOPPY', names=('BULLISH_ENGULFING',),
                        events=('BOS_SHAPE','FAILED_BREAK_SHAPE'), zones=('RETEST_FROM_ABOVE_SHAPE',))
        out = historical_context_hypotheses(current, prev)
        self.assertEqual({x['category'] for x in out['hints']}, {'MOMENTUM_SHIFT','POSSIBLE_REVERSAL','POSSIBLE_BREAKOUT',
                                                                  'FALSE_BREAKOUT_RISK','SIDEWAYS_RANGE','SUPPORT_RESISTANCE_REACTION'})
        self.assertTrue(all(x['decision'] == 'BLOCK' and x['probability'] is None and x['confirmation'] == 'UNCONFIRMED' for x in out['hints']))
        self.assertEqual(out['multi_timeframe']['status'], 'UNKNOWN')
        self.assertEqual((out['decision'],out['probability']), ('BLOCK',None))

    def test_no_prior_and_no_context_do_not_invent_evidence(self):
        self.assertEqual(historical_context_hypotheses(cycle(.1), None)['hints'], [])
        self.assertEqual(historical_context_hypotheses(cycle(.1), cycle(None))['hints'], [])
        self.assertEqual(historical_context_hypotheses(cycle(.1), cycle(.2))['hints'], [])
        self.assertNotIn('POSSIBLE_BREAKOUT', [x['category'] for x in historical_context_hypotheses(cycle(None, events=('WICK_REJECTION_SHAPE',)), None)['hints']])

    def test_actual_replay_prefix_stability_and_gap_reset(self):
        short = run(50); long = run(60)
        self.assertEqual([c.get('context_hypotheses') for c in short['cycles']],
                         [c.get('context_hypotheses') for c in long['cycles'][:50]])
        gap = run(60, gap=40)
        after = next(i for i,c in enumerate(gap['cycles']) if c['cycle'] == 'MISSED') + 1
        result = gap['cycles'][after]['context_hypotheses']
        self.assertNotIn('MOMENTUM_SHIFT', [x['category'] for x in result['hints']])
        self.assertEqual(result['multi_timeframe']['status'], 'UNKNOWN')
        self.assertEqual(gap['signal'], 'BLOCK')


if __name__ == '__main__': unittest.main()
