import datetime as dt
import io
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from backend.market_data import parse_twelve_data, fetch_twelve_data, FeedUnavailable

NOW = dt.datetime(2026,1,1,0,4,tzinfo=dt.timezone.utc).timestamp()
def payload():
    return {'meta':{'symbol':'EUR/USD','interval':'1min','exchange_timezone':'UTC'},
            'values':[{'datetime':f'2026-01-01 00:0{i}:00','open':'1','high':'2','low':'.5','close':'1.1'} for i in (2,1,0)]}

class ProviderBoundaryTests(unittest.TestCase):
    def test_monotonic_directions_and_reject_shuffled(self):
        p=payload()
        self.assertEqual(len(parse_twelve_data(p,'EUR/USD','1min',NOW)['candles']),3)
        p['values'].reverse(); self.assertEqual(len(parse_twelve_data(p,'EUR/USD','1min',NOW)['candles']),3)
        p['values']=[p['values'][0],p['values'][2],p['values'][1]]
        with self.assertRaises(FeedUnavailable): parse_twelve_data(p,'EUR/USD','1min',NOW)

    def test_bad_metadata_missing_rate_limit_and_bool(self):
        samples = [dict(payload(),meta=[]),dict(payload(),meta={**payload()['meta'],'exchange_timezone':'Asia/Dhaka'}),
                   dict(payload(),status='error',message='limit exceeded'),dict(payload(),values=[{}]),
                   dict(payload(),values=[{**payload()['values'][0],'open':True}]),
                   dict(payload(),meta={**payload()['meta'],'symbol':'GBP/USD'}),
                   dict(payload(),values=[payload()['values'][0],payload()['values'][0]])]
        for sample in samples:
            with self.subTest(sample=sample), self.assertRaises(FeedUnavailable): parse_twelve_data(sample,'EUR/USD','1min',NOW)
        with self.assertRaises(FeedUnavailable): parse_twelve_data(payload(),None,'1min',NOW)

    def test_rate_limit_duplicate_json_and_recovery_hide_credentials(self):
        import json
        class Response:
            def __init__(self, data): self.data=data
            def __enter__(self): return self
            def __exit__(self,*args): pass
            def read(self,n): return self.data
        with patch.dict('os.environ',{'TWELVE_DATA_API_KEY':'test-private-key'}), patch('backend.market_data.build_opener') as opener:
            opener.return_value.open.side_effect=HTTPError('https://x/?apikey=test-private-key',429,'quota',{},io.BytesIO())
            with self.assertRaises(FeedUnavailable) as e: fetch_twelve_data('EUR/USD','NORMAL',now=NOW)
            self.assertNotIn('test-private-key',str(e.exception))
            opener.return_value.open.side_effect=None
            opener.return_value.open.return_value=Response(b'{"meta":{},"meta":{}}')
            with self.assertRaises(FeedUnavailable): fetch_twelve_data('EUR/USD','NORMAL',now=NOW)
            opener.return_value.open.return_value=Response(json.dumps(payload()).encode())
            self.assertEqual(len(fetch_twelve_data('EUR/USD','NORMAL',now=NOW)['candles']),3)
