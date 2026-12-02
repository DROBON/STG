import datetime as dt
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from backend.candle_adapters import LocalCsvAdapter, TwelveDataAdapter, MarketScope, EvidenceState, eligible_live_analysis
from backend.research_batch import replay_batch, compare_batches, validate_batch
from backend.research_datasets import ResearchDatasetHistory
from backend.history_backup import snapshot

NOW = dt.datetime(2026,1,1,1,0,tzinfo=dt.timezone.utc)

def batch(account='DEMO', period=60, n=40, asset='EUR/USD', shift=0):
    scope = MarketScope(asset,'NORMAL',period,account)
    lines = ['datetime,open,high,low,close']
    start = NOW - dt.timedelta(seconds=period*n)
    for i in range(n):
        t = start + dt.timedelta(seconds=i*period)
        op = Decimal('1') + Decimal(i % 7)/100 + Decimal(shift)/100
        lines.append(f'{t.isoformat()},{op},{op+Decimal(".03")},{op-Decimal(".02")},{op+Decimal(".01")}')
    return LocalCsvAdapter(('\n'.join(lines)+'\n').encode()).fetch(scope,now=NOW)

class ResearchIntegration(unittest.TestCase):
    def test_csv_replay_and_context_are_deterministic(self):
        main, context = batch(), batch(period=300,n=8)
        a = replay_batch(main,context=context)
        b = replay_batch(main,context=context)
        self.assertEqual(a,b)
        self.assertEqual(a['signal'],'BLOCK')
        self.assertEqual(a['source_status'],'UNVERIFIED_IMPORT')
        self.assertEqual(a['adapter_provenance']['source_row_references'][0]['candle_id'],main.candles[0].candle_id)
        self.assertEqual(a['adapter_provenance']['context_source_reference'],context.source_reference)
        self.assertIn('technical',a['cycles'][-1]['market_research'])
        self.assertIn('pattern_lifecycles',a)
        self.assertIn('zone_lifecycles',a)
        self.assertIn('early_research',a)
        self.assertIn('multi_timeframe',a['cycles'][-1]['context_hypotheses'])
        for other in [batch(account='REAL',period=300,n=8), batch(asset='GBP/USD',period=300,n=8), batch()]:
            with self.assertRaises(ValueError): replay_batch(main,context=other)
        self.assertEqual(compare_batches(main,batch(shift=1))['overlap'],40)
        self.assertEqual(len(compare_batches(main,batch(shift=1))['different_ohlc']),40)
        with self.assertRaises(ValueError): compare_batches(main,batch(account='REAL'))

    def test_external_through_replay_unknown_account_no_promotion(self):
        scope = MarketScope('EUR/USD','NORMAL',60,'UNKNOWN')
        rows = [{'timestamp':(NOW-dt.timedelta(seconds=60*(10-i))).timestamp(), 'open':1, 'high':2, 'low':.5, 'close':1.1} for i in range(10)]
        payload = {'source':'Twelve Data','pair':'EUR/USD','market_type':'NORMAL','broker_compatible':False,'candles':rows}
        with patch('backend.market_data.fetch_twelve_data',return_value=payload):
            external = TwelveDataAdapter().fetch(scope,now=NOW)
        r = replay_batch(external)
        self.assertEqual((r['account_context'],r['source_status'],r['signal']),('UNKNOWN','EXTERNAL_PROVIDER_UNVERIFIED','BLOCK'))
        self.assertIn('early_research',r)
        self.assertIn('pattern_lifecycles',r)
        self.assertIn('zone_lifecycles',r)
        self.assertEqual(r['cycles'][0]['market_research']['technical']['input_context']['source'],'EXTERNAL_PROVIDER_UNVERIFIED')
        self.assertEqual(eligible_live_analysis(external)['decision'],'WAIT')
        with self.assertRaises(ValueError): replay_batch(external,context=batch(period=300,n=8))
        context_scope = replace(scope,period_seconds=300)
        ctx_rows = [{'timestamp':(NOW-dt.timedelta(seconds=300*(8-i))).timestamp(), 'open':1,'high':2,'low':.5,'close':1.1} for i in range(8)]
        with patch('backend.market_data.fetch_twelve_data',return_value={**payload,'candles':ctx_rows}):
            context = TwelveDataAdapter().fetch(context_scope,now=NOW)
        combined = replay_batch(external,context=context)
        self.assertEqual(combined['account_context'],'UNKNOWN')
        self.assertIn('multi_timeframe',combined['cycles'][-1]['context_hypotheses'])
        self.assertEqual(combined['signal'],'BLOCK')
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'external.sqlite'
            h=ResearchDatasetHistory(path); ids=h.record_many([external,context])
            self.assertEqual(ResearchDatasetHistory(path).replay(ids[0],'UNKNOWN',ids[1]),combined)
            with self.assertRaises(ValueError): h.get(ids[0],'DEMO')

    def test_strict_cli_replays_and_rejects_gaps(self):
        import json, subprocess, sys
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'input.csv'
            path.write_text('datetime,open,high,low,close\n2020-01-01T00:00:00Z,1,2,.5,1\n')
            command=[sys.executable,'-m','backend.candle_replay',str(path),'--asset','EUR/USD','--market-type','NORMAL',
                     '--account-context','DEMO','--period-seconds','60','--as-of','2020-01-01T00:01:00Z','--strict-adapter']
            result=subprocess.run(command,capture_output=True,text=True,check=True)
            self.assertEqual(json.loads(result.stdout)['signal'],'BLOCK')
            path.write_text(path.read_text()+'2020-01-01T00:02:00Z,1,2,.5,1\n')
            failure=subprocess.run(command,capture_output=True,text=True)
            self.assertNotEqual(failure.returncode,0)
            self.assertIn('MISSING_INTERVAL',failure.stderr)

    def test_forged_batch_fields_are_revalidated(self):
        original = batch()
        c = original.candles[0]
        for bad in [replace(original,state=EvidenceState.ELIGIBLE), replace(original,source_kind='LIVE'),
                    replace(original,candles=(replace(c,high=Decimal('.1')),)),
                    replace(original,candles=(c,c)), replace(original,candles=(replace(c,candle_id='forged'),)),
                    replace(original,candles=(replace(c,scope=replace(c.scope,account_context='REAL')),))]:
            with self.subTest(bad=bad), self.assertRaises(ValueError): validate_batch(bad)

class DatasetStorageTests(unittest.TestCase):
    def test_restart_dedup_scope_backup_and_restore(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/'datasets.sqlite'; history = ResearchDatasetHistory(path)
            first = batch(); second = batch(period=300,n=8)
            ids = history.record_many([first,second],now=100)
            before = history.replay(ids[0],'DEMO',ids[1])
            later = replace(first, retrieved_at=first.retrieved_at+dt.timedelta(seconds=3),
                candles=tuple(replace(c,retrieved_at=c.retrieved_at+dt.timedelta(seconds=3)) for c in first.candles))
            self.assertEqual(history.record_many([later],now=101),ids[:1])
            self.assertEqual(len(history.recent('DEMO')),2)
            self.assertEqual(history.recent('REAL'),[])
            with self.assertRaises(ValueError): history.get(ids[0],'REAL')
            history = ResearchDatasetHistory(path)
            self.assertEqual(before,history.replay(ids[0],'DEMO',ids[1]))
            backup = Path(d)/'backup.sqlite'; restored = Path(d)/'restored.sqlite'
            snapshot('candle-datasets',path,backup); snapshot('candle-datasets',backup,restored)
            self.assertEqual(before,ResearchDatasetHistory(restored).replay(ids[0],'DEMO',ids[1]))
            with self.assertRaises(ValueError): snapshot('candle-datasets',path,backup)

    def test_atomic_rollback_interruption_and_corrupt_snapshot(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/'db'; h = ResearchDatasetHistory(path)
            with sqlite3.connect(path) as db:
                db.execute("CREATE TRIGGER simulate_crash BEFORE INSERT ON datasets WHEN NEW.period=300 BEGIN SELECT RAISE(ABORT, 'interrupted'); END")
            with self.assertRaises(sqlite3.IntegrityError): h.record_many([batch(),batch(period=300,n=8)])
            with sqlite3.connect(path) as db:
                self.assertEqual(db.execute('SELECT COUNT(*) FROM datasets').fetchone()[0],0)
                db.execute('DROP TRIGGER simulate_crash')
            h = ResearchDatasetHistory(path)
            ident = h.record_many([batch()])[0]
            with sqlite3.connect(path) as db: db.execute("UPDATE datasets SET payload=payload || 'x' WHERE id=?",(ident,))
            with self.assertRaises(ValueError): h.get(ident,'DEMO')
            with self.assertRaises(ValueError): ResearchDatasetHistory(path)
            target = Path(d)/'bad-backup'
            with self.assertRaises(ValueError): snapshot('candle-datasets',path,target)
            self.assertFalse(target.exists())

    def test_process_crash_rolls_back_uncommitted_transaction(self):
        import subprocess, sys
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'db'; h=ResearchDatasetHistory(path)
            ident=h.record_many([batch()])[0]
            program = "import os,sqlite3,sys; db=sqlite3.connect(sys.argv[1]); db.execute('BEGIN IMMEDIATE'); db.execute(\"UPDATE datasets SET payload='partial' WHERE id=?\",(sys.argv[2],)); os._exit(9)"
            result=subprocess.run([sys.executable,'-c',program,str(path),ident],check=False)
            self.assertEqual(result.returncode,9)
            recovered=ResearchDatasetHistory(path)
            self.assertEqual(recovered.get(ident,'DEMO'),batch())

    def test_failed_validation_cannot_partially_insert(self):
        with tempfile.TemporaryDirectory() as d:
            h = ResearchDatasetHistory(Path(d)/'db'); b = batch()
            with self.assertRaises(ValueError): h.record_many([b, replace(b, source_kind='LIVE')])
            self.assertEqual(h.recent('DEMO'),[])
