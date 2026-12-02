import datetime as dt
import hashlib
import unittest
from dataclasses import replace
from unittest.mock import patch

from backend.candle_adapters import (LocalCsvAdapter, TwelveDataAdapter, MarketScope,
    EvidenceState, eligible_live_analysis)
from backend.market_data import FeedUnavailable

NOW = dt.datetime(2026, 1, 1, 0, 3, tzinfo=dt.timezone.utc)
SCOPE = MarketScope('EUR/USD', 'NORMAL', 60, 'DEMO')
HEADER = 'datetime,open,high,low,close\n'
ROWS = '2026-01-01T00:00:00Z,1,2,0.5,1.5\n2026-01-01T00:01:00Z,1,2,0.5,1.5\n'

class ImportAdapterTests(unittest.TestCase):
    def batch(self, data=HEADER + ROWS, scope=SCOPE, now=NOW):
        return LocalCsvAdapter(data.encode() if isinstance(data, str) else data).fetch(scope, now=now)

    def test_valid_bytes_provenance_and_unverified_closure(self):
        raw = ('\ufeff' + HEADER + ROWS).encode()
        b = self.batch(raw)
        self.assertEqual(b.state, EvidenceState.VALIDATED)
        self.assertEqual(b.source_reference, 'sha256:' + hashlib.sha256(raw).hexdigest())
        self.assertEqual(len(b.candles), 2)
        self.assertEqual(b.candles[0].closure, 'IMPORTED_CLOSURE_UNVERIFIED')
        self.assertEqual(eligible_live_analysis(b)['k3'], 'BLOCKED')
        self.assertEqual(b.preview()['account_verification'], 'UNVERIFIED')
        self.assertEqual(b.candles[0].start_utc, dt.datetime(2026,1,1,tzinfo=dt.timezone.utc))
        self.assertNotEqual(b.candles[0].candle_id, self.batch(scope=replace(SCOPE,account_context='REAL')).candles[0].candle_id)

    def test_timezone_conversion(self):
        b = self.batch(HEADER + '2026-01-01T06:00:00+06:00,1,2,0.5,1\n')
        self.assertEqual(b.state, EvidenceState.VALIDATED)
        self.assertEqual(b.candles[0].start_utc.hour, 0)

    def test_rejection_all_or_nothing(self):
        cases = [
            (HEADER + ROWS + ROWS.splitlines()[1] + '\n', 'DUPLICATE_TIMESTAMP'),
            (HEADER + '\n'.join(reversed(ROWS.strip().splitlines())) + '\n', 'OUT_OF_ORDER'),
            (HEADER + ROWS.splitlines()[0] + '\n2026-01-01T00:02:00Z,1,2,.5,1\n', 'MISSING_INTERVAL'),
            (HEADER + '2026-01-01T00:00:00,1,2,.5,1\n', 'INVALID_TIMESTAMP_OR_OHLC'),
            (HEADER + '2026-01-01T00:00:30Z,1,2,.5,1\n', 'INVALID_TIMESTAMP_OR_OHLC'),
            (HEADER + '2026-01-01T00:00:00Z,1,.9,.5,1\n', 'INVALID_TIMESTAMP_OR_OHLC'),
            (HEADER + '2026-01-01T00:00:00Z,1,NaN,.5,1\n', 'INVALID_TIMESTAMP_OR_OHLC'),
            (HEADER + '2026-01-01T00:03:00Z,1,2,.5,1\n', 'INCOMPLETE_OR_FUTURE'),
            (HEADER + '"broken,1,2,.5,1\n', 'MALFORMED_CSV'),
            (b'\xff', 'INVALID_UTF8'),
            ('datetime,open,high,low,close,open\n', 'INVALID_SCHEMA'),
            (HEADER + '2026-01-01T00:00:00Z,1,2\n', 'MALFORMED_ROW'),
            (HEADER, 'NO_ROWS'),
            ('datetime,open,high,low,close,asset\n2026-01-01T00:00:00Z,1,2,.5,1,GBP/USD\n','SCOPE_MISMATCH'),
            ('datetime,open,high,low,close,account_context\n2026-01-01T00:00:00Z,1,2,.5,1,REAL\n','SCOPE_MISMATCH'),
            ('datetime,open,high,low,close,market_type\n2026-01-01T00:00:00Z,1,2,.5,1,OTC\n','SCOPE_MISMATCH'),
            ('datetime,open,high,low,close,timeframe_seconds\n2026-01-01T00:00:00Z,1,2,.5,1,300\n','SCOPE_MISMATCH'),
        ]
        for data, reason in cases:
            with self.subTest(reason=reason, data=data):
                b = self.batch(data)
                self.assertEqual(b.state, EvidenceState.REJECTED)
                self.assertEqual(b.candles, ())
                self.assertIn(reason, [x.code for x in b.issues])
                self.assertEqual(eligible_live_analysis(b)['decision'], 'WAIT')

    def test_scope_and_limits(self):
        for args in [('EUR/USD','OTC',60,'DEMO'),('EUR/USD','NORMAL',True,'DEMO'),
                     ('GBP/USD','NORMAL',60,'UNVERIFIED'),('EUR/USD','NORMAL',42,'DEMO')]:
            with self.assertRaises(ValueError): MarketScope(*args)
        with self.assertRaises(ValueError): LocalCsvAdapter(b'x'*100001)
        with self.assertRaises(ValueError): self.batch(now=dt.datetime(2026,1,1))
        self.assertIn('TOO_MANY_ROWS',[i.code for i in self.batch(HEADER + ROWS.splitlines()[0]+'\n' + (ROWS.splitlines()[1]+'\n')*500).issues])

    def test_forged_trust_never_qualifies(self):
        b = self.batch()
        forged = replace(b, provider_id='trusted', source_kind='LIVE', state=EvidenceState.ELIGIBLE,
                         authorization='VERIFIED', feed_freshness='FRESH', eligibility=EvidenceState.ELIGIBLE)
        for candidate in [forged, {'trusted':True, 'state':'ELIGIBLE'}, None, object()]:
            result = eligible_live_analysis(candidate)
            self.assertEqual(result['decision'], 'WAIT')
            self.assertEqual(result['confirmed_signal'], 'BLOCK')
            self.assertEqual(result['k3'], 'BLOCKED')

class ExternalAdapterTests(unittest.TestCase):
    def test_failure_recovery_stale_and_scope(self):
        scope = replace(SCOPE, account_context='UNKNOWN')
        adapter = TwelveDataAdapter()
        def payload(t):
            return {'source':'Twelve Data','pair':'EUR/USD','market_type':'NORMAL','broker_compatible':False,
                    'candles':[{'timestamp':t,'open':1,'high':2,'low':.5,'close':1}]}
        with patch('backend.market_data.fetch_twelve_data', side_effect=[FeedUnavailable('secret'), payload(NOW.timestamp()-60), payload(NOW.timestamp()-600)]):
            failed = adapter.fetch(scope, now=NOW)
            recovered = adapter.fetch(scope, now=NOW)
            stale = adapter.fetch(scope, now=NOW)
        self.assertEqual(failed.state, EvidenceState.BLOCKED)
        self.assertNotIn('secret', str(failed.preview()))
        self.assertEqual(recovered.state, EvidenceState.VALIDATED)
        self.assertEqual(recovered.candles[0].scope.account_context, 'UNKNOWN')
        self.assertEqual(eligible_live_analysis(recovered)['k3'], 'BLOCKED')
        self.assertEqual(stale.state, EvidenceState.STALE)
        self.assertEqual(stale.candles, ())
        with self.assertRaises(ValueError): adapter.fetch(SCOPE, now=NOW)
        with patch('backend.market_data.fetch_twelve_data', return_value={**payload(NOW.timestamp()-60), 'pair':'GBP/USD'}):
            self.assertEqual(adapter.fetch(scope, now=NOW).state, EvidenceState.BLOCKED)

    def test_duplicate_out_of_order_incomplete_and_invalid_external(self):
        scope = replace(SCOPE, account_context='UNKNOWN')
        row = {'timestamp':NOW.timestamp()-60,'open':1,'high':2,'low':.5,'close':1}
        base = {'source':'Twelve Data','pair':'EUR/USD','market_type':'NORMAL','broker_compatible':False}
        for rows in [[row,row], [row,dict(row,timestamp=NOW.timestamp()-120)],
                     [dict(row,timestamp=NOW.timestamp())], [dict(row,high=0.9)],
                     [dict(row,timestamp=float('nan'))], [dict(row,timestamp=True)]]:
            with self.subTest(rows=rows), patch('backend.market_data.fetch_twelve_data', return_value={**base,'candles':rows}):
                self.assertEqual(TwelveDataAdapter().fetch(scope,now=NOW).state,EvidenceState.BLOCKED)
