import copy
import unittest

from backend.multi_timeframe_context import compare_closed_bars


def row(at, op='1.0', close='1.1'):
    return {'datetime':at, 'open':op, 'high':'1.2', 'low':'0.9', 'close':close}


def streams():
    identity = {'account_context':'DEMO', 'asset':'EUR/USD', 'market_type':'NORMAL'}
    return [dict(identity, period_seconds=60, rows=[row('2025-01-01T00:04:00Z')]),
            dict(identity, period_seconds=300, rows=[row('2025-01-01T00:00:00Z')])]


def compare(data, as_of='2025-01-01T00:05:00Z'):
    return compare_closed_bars(data, account_context='DEMO', asset='EUR/USD', as_of=as_of)


class MultiTimeframeContextTest(unittest.TestCase):
    def test_agreement_is_unconfirmed_block_and_evidence_scoped(self):
        result = compare(streams())
        self.assertEqual(result['status'], 'AGREE')
        self.assertEqual(result['decision'], 'BLOCK')
        self.assertEqual(result['confirmation'], 'UNCONFIRMED')
        self.assertIsNone(result['probability'])
        self.assertEqual(len(result['evidence_sha256']), 64)
        self.assertEqual(result['evidence']['account_context_claim'], 'DEMO')

    def test_disagreement_is_distinct_from_missing_and_neutral(self):
        data = streams()
        data[0]['rows'][0] = row('2025-01-01T00:04:00Z', '1.1', '1.0')
        self.assertEqual(compare(data)['status'], 'DISAGREE')
        data[1]['rows'].clear()
        self.assertEqual(compare(data)['status'], 'UNKNOWN')
        data = streams()
        data[1]['rows'][0] = row('2025-01-01T00:00:00Z', '1.0', '1.0')
        self.assertEqual(compare(data)['status'], 'UNKNOWN')

    def test_future_ohlc_never_enters_snapshot_and_stale_is_missing(self):
        data = streams()
        baseline = compare(data)
        data[0]['rows'].append(row('2025-01-01T00:05:00Z', '1.1', '1.0'))
        data[1]['rows'].append(row('2025-01-01T00:05:00Z'))
        self.assertEqual(compare(data), baseline)
        self.assertEqual(compare(streams(), '2025-01-01T00:06:00Z')['status'], 'UNKNOWN')
        self.assertEqual(compare(streams(), '2025-01-01T00:04:59Z')['status'], 'UNKNOWN')

    def test_identity_conflicts_and_otc_rejected_even_in_future(self):
        for key, value in [('market_type','OTC'), ('asset','GBP/USD'), ('account_context','REAL'), ('timeframe_seconds',300)]:
            data = streams()
            future = row('2025-01-01T00:05:00Z')
            future[key] = value
            data[0]['rows'].append(future)
            with self.subTest(key=key), self.assertRaises(ValueError): compare(data)
        data = streams(); data[1]['market_type'] = 'OTC'
        with self.assertRaises(ValueError): compare(data)
        data = streams(); data[1]['account_context'] = 'REAL'
        with self.assertRaises(ValueError): compare(data)

    def test_closed_invalid_duplicate_reordered_and_duplicate_period_rejected(self):
        data = streams(); data[0]['rows'][0]['high'] = '0.95'
        with self.assertRaises(ValueError): compare(data)
        data = streams(); data[0]['rows'].append(copy.deepcopy(data[0]['rows'][0]))
        with self.assertRaises(ValueError): compare(data)
        data = streams(); data[0]['rows'].append(row('2025-01-01T00:03:00Z'))
        with self.assertRaises(ValueError): compare(data)
        data = streams(); data[1]['period_seconds'] = 60
        with self.assertRaises(ValueError): compare(data)

    def test_scope_changes_evidence_and_future_rows_do_not_mask_identity(self):
        data = streams()
        other = copy.deepcopy(data)
        for stream in other: stream['account_context'] = 'REAL'
        real = compare_closed_bars(other, account_context='REAL', asset='EUR/USD', as_of='2025-01-01T00:05:00Z')
        self.assertNotEqual(compare(data)['evidence_sha256'], real['evidence_sha256'])
        with self.assertRaises(ValueError): compare(other)


if __name__ == '__main__':
    unittest.main()
