"""Synthetic offline hypotheses; never a live prediction or broker outcome."""
import datetime as dt
import unittest
from backend.dual_market_research import analyze_research_csv
from backend.early_research import historical_hypotheses


def dataset(n, *, gap=None, reverse_at=None):
    base = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
    out = ['datetime,open,high,low,close']
    for i in range(n):
        t = base + dt.timedelta(minutes=i + (1 if gap is not None and i >= gap else 0))
        price = 100 + i * .1
        close = price + .1 if reverse_at is None or i < reverse_at else price - .1
        out.append(f'{t.isoformat()},{price:.2f},{price+.20:.2f},{price-.20:.2f},{close:.2f}')
    return '\n'.join(out)


def run(n, **kwargs):
    return analyze_research_csv(dataset(n, **kwargs), 'EUR/USD', 'NORMAL', 60, '2026-01-02T00:00:00Z', account_context='DEMO')


class EarlyResearchTests(unittest.TestCase):
    def test_prefix_id_is_causal_and_hypothetical_outcome_is_separate(self):
        early = run(50)['early_research']; later = run(70)['early_research']
        self.assertEqual(len(early['records']), 1)
        a, b = early['records'][0], later['records'][0]
        self.assertEqual({k:v for k,v in a.items() if k not in ('outcome','lifecycle')},
                         {k:v for k,v in b.items() if k not in ('outcome','lifecycle')})
        self.assertEqual(a['lifecycle']['events'][0], b['lifecycle']['events'][0])
        self.assertEqual(a['lifecycle']['status'], 'UNRESOLVED')
        self.assertEqual(b['lifecycle']['status'], 'EXPIRED')
        self.assertEqual(a['outcome']['result'], 'UNKNOWN')
        self.assertEqual(b['outcome']['result'], 'CORRECT')
        self.assertEqual(b['outcome']['classification'], 'HYPOTHETICAL_ONLY')
        self.assertEqual((b['decision'], b['calibration_status'], b['probability']), ('BLOCK','INSUFFICIENT_VALIDATION',None))
        self.assertEqual(b['account_context_claim'], 'DEMO')
        self.assertEqual(len(later['records']), 1)  # Persistent same condition does not duplicate records.

    def test_bearish_and_opposed_momentum_do_not_create_live_signal(self):
        base = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
        rows = ['datetime,open,high,low,close']
        for i in range(60):
            p = 100 - i * .1
            rows.append(f'{(base + dt.timedelta(minutes=i)).isoformat()},{p:.2f},{p+.2:.2f},{p-.2:.2f},{p-.1:.2f}')
        report = analyze_research_csv('\n'.join(rows), 'EUR/USD', 'NORMAL', 60, '2026-01-02T00:00:00Z', account_context='DEMO')
        record = report['early_research']['records'][0]
        self.assertEqual((record['category'], record['direction_hypothesis']), ('Early Bearish', 'DOWN'))
        self.assertEqual((record['decision'], record['outcome']['classification']), ('BLOCK', 'HYPOTHETICAL_ONLY'))
        cycles = report['cycles']
        for c in cycles:
            if c.get('cycle') == 'ANALYZED' and c['market_research']['technical']['rsi_14'] is not None:
                c['market_research']['technical']['rsi_14'] = 70  # deliberately conflicts with EMA trend
        self.assertEqual(historical_hypotheses(cycles, asset='EUR/USD', account_context='DEMO', period=60,
                                               input_digest=report['input_utf8_sha256'])['records'], [])

    def test_gap_or_incomplete_future_never_invents_outcome(self):
        report = run(70, gap=52)
        self.assertEqual(report['early_research']['records'][0]['outcome']['result'], 'UNKNOWN')
        self.assertEqual(report['early_research']['records'][0]['outcome']['reason'], 'MISSING_INVALID_OR_NONCONTIGUOUS_FUTURE_CANDLE')
        self.assertEqual(report['signal'], 'BLOCK')

    def test_historical_lifecycle_invalidates_or_expires_only_on_contiguous_evidence(self):
        original = run(50)['early_research']['records'][0]
        inverted = run(51, reverse_at=50)['early_research']['records'][0]
        expiry = run(60)['early_research']['records'][0]
        gapped = run(60, gap=52)['early_research']['records'][0]
        self.assertEqual(original['lifecycle']['status'], 'UNRESOLVED')
        self.assertEqual(inverted['lifecycle']['status'], 'INVALIDATED')
        self.assertEqual(inverted['lifecycle']['events'][1]['reason'], 'PRESSURE_CONDITIONS_CHANGED')
        self.assertEqual(expiry['lifecycle']['status'], 'EXPIRED')
        self.assertEqual(expiry['lifecycle']['events'][1]['event_at'], expiry['expiry'])
        self.assertEqual(gapped['lifecycle']['status'], 'UNRESOLVED')
        self.assertEqual(original['prediction_id'], inverted['prediction_id'])
        self.assertEqual(original['lifecycle']['events'][0], inverted['lifecycle']['events'][0])
        self.assertNotEqual(inverted['lifecycle']['events'][1]['evidence_sha256'], expiry['lifecycle']['events'][1]['evidence_sha256'])
        self.assertEqual((expiry['decision'], expiry['probability']), ('BLOCK', None))

    def test_context_and_mapping_are_explicit(self):
        report = run(60); cycle = report['cycles']
        real = historical_hypotheses(cycle, asset='EUR/USD', account_context='REAL', period=60, input_digest=report['input_utf8_sha256'])
        self.assertNotEqual(real['records'][0]['prediction_id'], report['early_research']['records'][0]['prediction_id'])
        disabled = historical_hypotheses(cycle, asset='EUR/USD', account_context='DEMO', period=900, input_digest=report['input_utf8_sha256'])
        self.assertEqual(disabled['status'], 'DISABLED_TIMEFRAME_MAPPING')
        self.assertEqual(disabled['records'], [])
        with self.assertRaises(ValueError): historical_hypotheses(cycle, asset='EUR/USD', account_context='UNKNOWN', period=60, input_digest='a'*64)
        with self.assertRaises(ValueError): historical_hypotheses(cycle, asset='EUR/USD', account_context='DEMO', period=60, input_digest='x'*64)


if __name__ == '__main__': unittest.main()
