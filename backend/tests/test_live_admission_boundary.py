import datetime as dt
import hashlib
from dataclasses import replace
from decimal import Decimal
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from backend.candle_adapters import LocalCsvAdapter, MarketScope, eligible_live_analysis
from backend.critical_gates import DUAL_GATE_IDS
from backend.history_backup import snapshot
from backend.k3_evaluator import Candidate
from backend.live_evidence_store import VerifiedLiveStore
from backend.live_k3 import LiveK3Coordinator
from backend.live_source import (AcquisitionRequest, AuthenticatedLiveSource, LiveAcquisitionService,
    LiveCandleClaim, LiveScope, SourceKind, inspect_claim)

NOW = dt.datetime(2026,1,1,0,2,tzinfo=dt.timezone.utc)
SCOPE = LiveScope('EUR/USD','NORMAL','DEMO','opaque-test-account',60)
CANDIDATE = Candidate('candidate','EUR/USD','NORMAL','DEMO',60,'candle-1','UP',3)
REQUEST = AcquisitionRequest('candidate',3,'claimed-source',SCOPE,'candle-1',hashlib.sha256(b'ticket').hexdigest())

def claim(**changes):
    base = LiveCandleClaim('claimed-source',SourceKind.AUTHORIZED_LIVE_MARKET,SCOPE,'candle-1',
        NOW-dt.timedelta(seconds=60),Decimal('1'),Decimal('2'),Decimal('.5'),Decimal('1.5'),NOW,
        'self-claimed-authorization','self-claimed-account','self-claimed-ohlc','self-claimed-closure',
        'self-claimed-acquisition','candidate',3,REQUEST.nonce_hash)
    return replace(base,**changes)

class AdmissionTests(unittest.TestCase):
    def test_no_adapter_can_self_register_or_self_attest(self):
        with self.assertRaises(TypeError): AuthenticatedLiveSource()
        result=inspect_claim(claim(),REQUEST,now=NOW)
        self.assertEqual(result.state,'BLOCKED')
        self.assertIn('NO_APPROVED_SOURCE_ISSUER',result.reasons)
        self.assertIn('NO_VERIFIED_BROKER_ACCOUNT_BINDING',result.reasons)
        self.assertIn('NO_INDEPENDENT_CLOSURE_EVIDENCE',result.reasons)
        self.assertEqual(LiveAcquisitionService().acquire(REQUEST).state,'BLOCKED')
        self.assertEqual(LiveAcquisitionService().status()['configured_sources'],0)
        for kind in (SourceKind.USER_IMPORT,SourceKind.HISTORICAL_RESEARCH,SourceKind.SCREEN_OBSERVATION,SourceKind.BROKER_ACCOUNT_IDENTITY):
            result=inspect_claim(claim(source_kind=kind),REQUEST,now=NOW)
            self.assertIn('UNSUPPORTED_SOURCE_KIND',result.reasons)
            self.assertEqual(result.state,'REJECTED')
        for obj in (None, {'verified':True,'eligibility':'ELIGIBLE'}, object()):
            self.assertEqual(inspect_claim(obj,REQUEST,now=NOW).state,'REJECTED')
            self.assertEqual(eligible_live_analysis(obj)['confirmed_signal'],'BLOCK')

    def test_scope_time_closure_ohlc_and_provenance_contradictions(self):
        cases = [
            (claim(source_id='other'),'SOURCE_MISMATCH'),
            (claim(scope=replace(SCOPE,account_context='REAL')),'SCOPE_MISMATCH'),
            (claim(scope=replace(SCOPE,account_ref='other-account')),'SCOPE_MISMATCH'),
            (claim(scope=replace(SCOPE,asset='GBP/USD')),'SCOPE_MISMATCH'),
            (claim(scope=replace(SCOPE,period_seconds=300)),'SCOPE_MISMATCH'),
            (claim(candle_id='other'),'CANDLE_ID_MISMATCH'),
            (claim(nonce_hash='f'*64),'CANDIDATE_OR_NONCE_MISMATCH'),
            (claim(candidate_revision=4),'CANDIDATE_OR_NONCE_MISMATCH'),
            (claim(acquired_at=NOW-dt.timedelta(seconds=11)),'STALE_OR_INVALID_ACQUISITION'),
            (claim(acquired_at=NOW+dt.timedelta(seconds=1)),'STALE_OR_INVALID_ACQUISITION'),
            (claim(market_start=NOW),'INVALID_MARKET_TIME_OR_INCOMPLETE'),
            (claim(market_start=NOW.replace(tzinfo=None)),'INVALID_MARKET_TIME_OR_INCOMPLETE'),
            (claim(market_start=NOW-dt.timedelta(seconds=600)),'STALE_MARKET_CANDLE'),
            (claim(high=Decimal('.7')),'INVALID_OHLC'),
            (claim(open=Decimal('NaN')),'INVALID_OHLC'),
            (claim(closure_evidence=''),'MISSING_CLOSURE_EVIDENCE'),
            (claim(account_evidence=''),'MISSING_ACCOUNT_EVIDENCE'),
            (claim(authorization_evidence=''),'MISSING_AUTHORIZATION_EVIDENCE'),
        ]
        for candidate, reason in cases:
            with self.subTest(reason=reason): self.assertIn(reason,inspect_claim(candidate,REQUEST,now=NOW).reasons)
        for scope in [('EUR/USD','OTC','DEMO','id',60),('EUR/USD','NORMAL','UNKNOWN','id',60),('EUR/USD','NORMAL','REAL','',60)]:
            with self.assertRaises(ValueError): LiveScope(*scope)

class K3IntegrationTests(unittest.TestCase):
    def test_missing_source_triggers_no_fabricated_acquisition_and_all_gates(self):
        k3=LiveK3Coordinator(); ticket=k3.issue(CANDIDATE,'source-1',SCOPE)
        result=k3.evaluate(ticket,CANDIDATE,'source-1',SCOPE)
        self.assertEqual((result['status'],result['performed'],result['decision']),('BLOCKED',False,'WAIT'))
        self.assertEqual(result['acquisition']['state'],'BLOCKED')
        self.assertIn('FRESH_ACQUISITION_NOT_PERFORMED',result['acquisition']['reasons'])
        self.assertEqual(len(result['gate_report']['gates']),28)
        self.assertEqual(set(result['gate_report']['blocking_gates']),set(DUAL_GATE_IDS))
        self.assertEqual(k3.evaluate(ticket,CANDIDATE,'source-1',SCOPE)['status'],'FAIL')

    def test_source_candidate_scope_substitution_and_concurrency(self):
        k3=LiveK3Coordinator()
        for candidate,source,scope,reason in [
            (replace(CANDIDATE,candidate_id='other'),'source-1',SCOPE,'CANDIDATE_SCOPE_OR_REVISION_MISMATCH'),
            (CANDIDATE,'source-2',SCOPE,'SOURCE_MISMATCH'),
            (CANDIDATE,'source-1',replace(SCOPE,account_ref='other'),'SCOPE_MISMATCH')]:
            ticket=k3.issue(CANDIDATE,'source-1',SCOPE)
            with patch.object(k3._source,'acquire',wraps=k3._source.acquire) as acquire:
                result=k3.evaluate(ticket,candidate,source,scope)
                acquire.assert_not_called()
            self.assertIn(reason,result['failures'])
            self.assertEqual(k3.evaluate(ticket,CANDIDATE,'source-1',SCOPE)['status'],'FAIL')
        ticket=k3.issue(CANDIDATE,'source-1',SCOPE)
        with patch.object(k3._source,'acquire',wraps=k3._source.acquire) as acquire:
            with ThreadPoolExecutor(max_workers=8) as pool:
                results=list(pool.map(lambda _:k3.evaluate(ticket,CANDIDATE,'source-1',SCOPE),range(8)))
            self.assertEqual(acquire.call_count,1)
        self.assertEqual(sum(r['status']=='BLOCKED' for r in results),1)
        self.assertEqual(sum(r['status']=='FAIL' for r in results),7)

    def test_forged_acquisition_and_source_failure_never_grant_admission(self):
        from backend.live_source import AdmissionResult
        k3=LiveK3Coordinator()
        ticket=k3.issue(CANDIDATE,'source-1',SCOPE)
        with patch.object(k3._source,'acquire',return_value=AdmissionResult('ELIGIBLE',('FORGED',))):
            result=k3.evaluate(ticket,CANDIDATE,'source-1',SCOPE)
        self.assertEqual((result['status'],result['acquisition']['state']),('BLOCKED','BLOCKED'))
        self.assertIn('UNSUPPORTED_ACQUISITION_RESULT',result['acquisition']['reasons'])
        ticket=k3.issue(CANDIDATE,'source-1',SCOPE)
        with patch.object(k3._source,'acquire',side_effect=RuntimeError('secret-test')):
            result=k3.evaluate(ticket,CANDIDATE,'source-1',SCOPE)
        self.assertIn('ACQUISITION_FAILED',result['acquisition']['reasons'])
        self.assertNotIn('secret-test',str(result))
        self.assertEqual(k3.evaluate(ticket,CANDIDATE,'source-1',SCOPE)['status'],'FAIL')

    def test_expiry_and_restart_never_acquire(self):
        k3=LiveK3Coordinator(); ticket=k3.issue(CANDIDATE,'source-1',SCOPE)
        original,source,scope,issued,wall = k3._pending[ticket]
        k3._pending[ticket] = (original,source,scope,issued-16,wall-16)
        with patch.object(k3._source,'acquire',wraps=k3._source.acquire) as acquire:
            result=k3.evaluate(ticket,CANDIDATE,'source-1',SCOPE)
            acquire.assert_not_called()
        self.assertIn('NONCE_EXPIRED_OR_CLOCK_CHANGED',result['failures'])
        ticket=k3.issue(CANDIDATE,'source-1',SCOPE)
        original,source,scope,issued,wall = k3._pending[ticket]
        k3._pending[ticket] = (original,source,scope,issued,wall+5)
        with patch.object(k3._source,'acquire',wraps=k3._source.acquire) as acquire:
            result=k3.evaluate(ticket,CANDIDATE,'source-1',SCOPE)
            acquire.assert_not_called()
        self.assertIn('NONCE_EXPIRED_OR_CLOCK_CHANGED',result['failures'])
        ticket=k3.issue(CANDIDATE,'source-1',SCOPE)
        self.assertEqual(LiveK3Coordinator().evaluate(ticket,CANDIDATE,'source-1',SCOPE)['status'],'FAIL')
        with self.assertRaises(ValueError): k3.issue(CANDIDATE,'source-1',replace(SCOPE,account_context='REAL'))

class LiveStoreTests(unittest.TestCase):
    def test_rejects_every_claim_including_research_and_restores_empty(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); db=root/'live.sqlite'; store=VerifiedLiveStore(db)
            research = LocalCsvAdapter(b'datetime,open,high,low,close\n2026-01-01T00:00:00Z,1,2,.5,1\n').fetch(
                MarketScope('EUR/USD','NORMAL',60,'DEMO'),now=NOW)
            for data in (claim(),research,research.candles[0],{'verified':True},None):
                self.assertIn(store.record(data,REQUEST,now=NOW).state,('BLOCKED','REJECTED'))
                self.assertIn(store.record_correction(data,REQUEST,now=NOW).state,('BLOCKED','REJECTED'))
            self.assertEqual(store.status()['candles'],0)
            snapshot('live-evidence',db,root/'backup.sqlite')
            snapshot('live-evidence',root/'backup.sqlite',root/'restore.sqlite')
            self.assertEqual(VerifiedLiveStore(root/'restore.sqlite').status()['corrections'],0)
            with self.assertRaises(ValueError): snapshot('candle-datasets',db,root/'wrong.sqlite')
            with self.assertRaises(ValueError): snapshot('live-evidence',db,root/'backup.sqlite')

    def test_crash_rolls_back_and_nonempty_fails_integrity(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); db=root/'live.sqlite'; VerifiedLiveStore(db)
            sql="INSERT INTO verified_candles VALUES ('s','c','a','DEMO','EUR/USD','NORMAL',60,'t','p','hash')"
            script="import sqlite3,sys,os; d=sqlite3.connect(sys.argv[1]); d.execute('BEGIN IMMEDIATE'); d.execute(sys.argv[2]); os._exit(9)"
            result=subprocess.run([sys.executable,'-c',script,str(db),sql],check=False)
            self.assertEqual(result.returncode,9)
            self.assertEqual(VerifiedLiveStore(db).status()['candles'],0)
            # Direct tampering is never admitted; constraints are defense-in-depth,
            # and startup/snapshot reject even a structurally valid inserted row.
            with sqlite3.connect(db) as con:
                con.execute(sql)
                with self.assertRaises(sqlite3.IntegrityError): con.execute(sql)
                with self.assertRaises(sqlite3.IntegrityError): con.execute("UPDATE verified_candles SET payload='changed'")
                with self.assertRaises(sqlite3.IntegrityError): con.execute("DELETE FROM verified_candles")
            with self.assertRaises(ValueError): VerifiedLiveStore(db)
            with self.assertRaises(ValueError): snapshot('live-evidence',db,root/'unsafe-backup')
            self.assertFalse((root/'unsafe-backup').exists())

    def test_schema_duplicate_scope_and_correction_constraints_roll_back(self):
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/'live.sqlite'; store=VerifiedLiveStore(db)
            with sqlite3.connect(db) as con:
                con.execute('PRAGMA foreign_keys=ON'); con.execute('BEGIN IMMEDIATE')
                candle=('s','c','account','DEMO','EUR/USD','NORMAL',60,'t','payload','digest')
                con.execute('INSERT INTO verified_candles VALUES (?,?,?,?,?,?,?,?,?,?)',candle)
                with self.assertRaises(sqlite3.IntegrityError):
                    con.execute('INSERT INTO verified_candles VALUES (?,?,?,?,?,?,?,?,?,?)',('s','other','account','DEMO','EUR/USD','NORMAL',60,'t','changed','digest'))
                con.execute('INSERT INTO corrections VALUES (?,?,?,?,?,?)',('correction-1','s','c',1,'payload','digest'))
                with self.assertRaises(sqlite3.IntegrityError):
                    con.execute('INSERT INTO corrections VALUES (?,?,?,?,?,?)',('correction-2','s','c',1,'other','digest'))
                with self.assertRaises(sqlite3.IntegrityError):
                    con.execute('INSERT INTO corrections VALUES (?,?,?,?,?,?)',('correction-3','s','missing',1,'other','digest'))
                with self.assertRaises(sqlite3.IntegrityError): con.execute('UPDATE corrections SET payload=?',('changed',))
                con.rollback()
            self.assertEqual(store.status()['candles'],0)
            self.assertEqual(store.status()['corrections'],0)

    def test_schema_mismatch_and_research_database_are_not_promoted(self):
        from backend.research_datasets import ResearchDatasetHistory
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); research=root/'research.sqlite'; ResearchDatasetHistory(research)
            with self.assertRaises(ValueError): VerifiedLiveStore(research)
            live=root/'live.sqlite'; VerifiedLiveStore(live)
            with sqlite3.connect(live) as con: con.execute('DROP TRIGGER verified_candles_no_delete')
            with self.assertRaises(ValueError): VerifiedLiveStore(live)
