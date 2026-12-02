"""Synthetic causal zone lifecycle tests, not evidence of real levels."""
import copy
import datetime as dt
from pathlib import Path
import tempfile
import time
import unittest
from backend.dual_market_research import analyze_research_csv
from backend.history_backup import snapshot
from backend.zone_history import ZoneHistory


def csv_data(n=8, *, breakout=True, gap=None, account='DEMO'):
    base = dt.datetime(2026,1,1,tzinfo=dt.timezone.utc)
    lows = ['.95','.9','.8','.9','.95','.95','.8','.6']
    rows = ['datetime,open,high,low,close,market_type,account_context']
    for i in range(n):
        low = lows[i] if i < len(lows) else '.95'
        close = '.7' if i == 7 and breakout else '1'
        stamp = base + dt.timedelta(minutes=i + (1 if gap is not None and i >= gap else 0))
        rows.append(f'{stamp.isoformat()},1,1.1,{low},{close},NORMAL,{account}')
    return '\n'.join(rows) + '\n'


def replay(csv, account='DEMO', asset='EUR/USD'):
    r = analyze_research_csv(csv,asset,'NORMAL',60,'2026-01-02T00:00:00Z',account_context=account)
    r['account_context'] = account
    return r


class ZoneHistoryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name); self.path = self.root / 'zones.db'
        self.history = ZoneHistory(self.path)

    def test_zone_creation_retest_breakout_and_recovery(self):
        short, full = replay(csv_data(6)), replay(csv_data())
        original = next(z for z in short['zone_lifecycles'] if z['kind'] == 'SUPPORT')
        expanded = next(z for z in full['zone_lifecycles'] if z['id'] == original['id'])
        self.assertEqual(expanded['events'][:1], original['events'])
        self.assertEqual([e['state'] for e in expanded['events']], ['CREATED','RETEST','REJECTION','BREAKOUT','INVALIDATED'])
        self.assertEqual((expanded['strength'], expanded['status']), (2,'INVALIDATED'))
        self.assertEqual({z['kind'] for z in full['zone_lifecycles']}, {'SUPPORT','DEMAND_PROXY'})
        self.history.record_research(short,time.time())
        self.history = ZoneHistory(self.path)
        self.assertGreater(self.history.record_research(full,time.time())['events_added'],0)
        stored = next(z for z in self.history.recent('DEMO') if z['id'] == original['id'])
        self.assertEqual(stored,expanded)
        self.assertEqual(self.history.recent('REAL'),[])
        self.assertEqual(self.history.record_research(full,time.time())['events_added'],0)
        snapshot('zones',self.path,self.root / 'copy.db'); snapshot('zones',self.root / 'copy.db',self.root / 'restored.db')
        self.assertEqual(ZoneHistory(self.root / 'restored.db').recent('DEMO'),self.history.recent('DEMO'))
        with self.assertRaises(ValueError): snapshot('patterns',self.path,self.root / 'wrong.db')

    def test_gap_unresolved_conflict_and_isolation(self):
        short = replay(csv_data(6)); broken = replay(csv_data())
        ident = next(z['id'] for z in short['zone_lifecycles'] if z['kind'] == 'SUPPORT')
        missing = replay(csv_data(8,gap=6))
        self.assertEqual(next(z for z in missing['zone_lifecycles'] if z['id'] == ident)['status'],'UNRESOLVED')
        self.history.record_research(broken,time.time())
        with self.assertRaisesRegex(ValueError,'conflicting immutable'): self.history.record_research(replay(csv_data(8,breakout=False)),time.time())
        forged = copy.deepcopy(broken); forged['zone_lifecycles'][0]['market_type_claim'] = 'OTC'
        with self.assertRaises(ValueError): self.history.record_research(forged,time.time())
        real = replay(csv_data(account='REAL'),'REAL')
        self.history.record_research(real,time.time())
        self.assertTrue(all(z['account_context_claim']=='REAL' for z in self.history.recent('REAL')))
        self.assertTrue(set(z['id'] for z in self.history.recent('REAL')).isdisjoint(z['id'] for z in self.history.recent('DEMO')))
        with self.assertRaises(ValueError): self.history.recent('UNKNOWN')

    def test_resistance_and_supply_proxy_rejection_and_break(self):
        base = dt.datetime(2026,1,1,tzinfo=dt.timezone.utc)
        highs = ['1.05','1.1','1.2','1.1','1.05','1.05','1.2','1.4']
        rows = ['datetime,open,high,low,close,market_type,account_context']
        for i, high in enumerate(highs):
            rows.append(f'{(base+dt.timedelta(minutes=i)).isoformat()},1,{high},.9,{"1.3" if i==7 else "1"},NORMAL,DEMO')
        result = replay('\n'.join(rows)+'\n')
        zones = result['zone_lifecycles']
        self.assertEqual({z['kind'] for z in zones}, {'RESISTANCE','SUPPLY_PROXY'})
        self.assertTrue(all(z['status']=='INVALIDATED' for z in zones))
        self.assertTrue(all([e['state'] for e in z['events']] == ['CREATED','RETEST','REJECTION','BREAKOUT','INVALIDATED'] for z in zones))
        self.history.record_research(result,time.time())
        self.assertEqual({z['kind'] for z in self.history.recent('DEMO')}, {'RESISTANCE','SUPPLY_PROXY'})

    def test_expiry_after_twenty_contiguous_bars(self):
        data = replay(csv_data(28,breakout=False))
        zone = next(z for z in data['zone_lifecycles'] if z['kind']=='SUPPORT' and z['created_start'].endswith('00:05:00+00:00'))
        self.assertEqual(zone['status'],'EXPIRED')
        self.history.record_research(data,time.time())
        self.assertEqual(next(z for z in self.history.recent('DEMO',100) if z['id']==zone['id'])['status'],'EXPIRED')


if __name__ == '__main__': unittest.main()
