"""Synthetic user claims; no verified news, outcomes or trades."""
import unittest
from backend.risk_controls import preview, parse_manual_calendar


def args(**kw):
    return {'account_context':'DEMO', 'market_type':'NORMAL', 'asset':'EUR/USD', 'calendar_csv':'',
            'now':'2026-01-01T12:00:00Z', 'before_minutes':30, 'after_minutes':10,
            'balance':'1000', 'risk_percent':'1', 'max_risk_percent':'2', 'loss_per_unit':'0.25',
            'daily_loss':'0', 'daily_loss_limit':'100', 'consecutive_losses':0, 'loss_limit':3,
            'cooldown_remaining_minutes':0, **kw}


class RiskPreviewTests(unittest.TestCase):
    def test_unknown_news_and_position_size_are_not_authorization(self):
        result = preview(**args())
        self.assertEqual(result['decision'], 'WAIT')
        self.assertEqual(result['news_status'], 'NEWS_DATA_UNAVAILABLE')
        self.assertEqual(result['news_coverage'], 'UNKNOWN')
        self.assertEqual(result['position_calculator']['risk_budget'], '10')
        self.assertEqual(result['position_calculator']['max_units_floor'], '40')
        self.assertEqual(result['classification'], 'USER_CLAIM_UNVERIFIED')

    def test_risk_limits_and_high_impact_event_block(self):
        calendar = ('timestamp,currency,impact,title\n'
                    '2026-01-01T12:30:00+00:00,EUR,HIGH,Rate decision\n'
                    '2026-01-01T11:50:00Z,USD,HIGH,Employment\n'
                    '2026-01-01T12:00:00Z,JPY,HIGH,Unrelated\n')
        result = preview(**args(calendar_csv=calendar, risk_percent='3', daily_loss='100', consecutive_losses=3,
                                cooldown_remaining_minutes=5))
        self.assertEqual(result['decision'], 'BLOCK')
        self.assertEqual(len(result['matching_events']), 2)
        self.assertEqual(set(result['risk_reasons']), {'MAX_RISK_EXCEEDED', 'DAILY_LOSS_LIMIT',
                         'LOSS_STREAK_LIMIT', 'COOLDOWN_ACTIVE', 'MANUAL_HIGH_IMPACT_EVENT'})
        self.assertEqual(result['news_coverage'], 'UNKNOWN')

    def test_asymmetric_windows_timezone_and_unrelated_events(self):
        header = 'timestamp,currency,impact,title\n'
        outside = header + '2026-01-01T11:49:59Z,EUR,HIGH,Past\n2026-01-01T12:30:01Z,USD,HIGH,Future\n'
        self.assertEqual(preview(**args(calendar_csv=outside))['news_status'], 'NEWS_DATA_UNAVAILABLE')
        match = header + '2026-01-01T07:15:00-05:00,USD,HIGH,US event\n'
        self.assertEqual(preview(**args(calendar_csv=match))['decision'], 'BLOCK')
        with self.assertRaises(ValueError): parse_manual_calendar(header + '2026-01-01T12:00:00,USD,HIGH,No timezone\n')

    def test_invalid_and_missing_inputs_fail_closed(self):
        invalid = ({'account_context':'UNKNOWN'}, {'market_type':'OTC'}, {'asset':'EUR/USD OTC'},
                   {'risk_percent':'nan'}, {'balance':'0'}, {'loss_per_unit':0}, {'daily_loss_limit':'0'},
                   {'consecutive_losses':True}, {'loss_limit':0}, {'before_minutes':-1},
                   {'calendar_csv':None}, {'calendar_csv':'x' * 32769}, {'now':'2026-01-01T12:00:00'},
                   {'calendar_csv':'timestamp,currency,impact,title\n2026-01-01T12:00:00Z,USD,SEVERE,Event\n'})
        for bad in invalid:
            with self.subTest(bad=bad), self.assertRaises(ValueError): preview(**args(**bad))
        self.assertEqual(preview(**args(account_context='REAL'))['account_context'], 'REAL')


if __name__ == '__main__': unittest.main()
