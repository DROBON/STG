"""Opt-in private, immutable, unverified candle datasets for reproducible replay.

Not a verified feed or live history. Checksums detect accidental corruption, not
malicious edits. SQLite transactions and non-overwriting snapshots are used.
"""
from contextlib import closing
from datetime import datetime
from decimal import Decimal
import hashlib
import json
import sqlite3
import threading
import time

if __package__:
    from .detection_history import _private_file
    from .candle_adapters import AdapterBatch, Candle, MarketScope, EvidenceState
    from .research_batch import validate_batch, replay_batch
else:
    from detection_history import _private_file
    from candle_adapters import AdapterBatch, Candle, MarketScope, EvidenceState
    from research_batch import validate_batch, replay_batch

MAX_DATASETS = 100
MAX_PAYLOAD = 500000


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False)


def _digest(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def _dataset_id(text):
    value = json.loads(text)
    del value['retrieved_at']
    return _digest(_json(value))


def encode_batch(batch):
    validate_batch(batch)
    s = batch.scope
    data = {'version':1, 'provider_id':batch.provider_id, 'source_kind':batch.source_kind,
            'source_reference':batch.source_reference, 'retrieved_at':batch.retrieved_at.isoformat(),
            'asset':s.asset, 'market_type':s.market_type, 'period_seconds':s.period_seconds,
            'account_context':s.account_context, 'authorization':batch.authorization, 'feed_freshness':batch.feed_freshness,
            'candles':[[c.candle_id,c.start_utc.isoformat(),str(c.open),str(c.high),str(c.low),str(c.close)] for c in batch.candles]}
    text = _json(data)
    if len(text) > MAX_PAYLOAD: raise ValueError('dataset too large')
    return text


def decode_batch(text):
    if not isinstance(text, str) or len(text) > MAX_PAYLOAD: raise ValueError('invalid dataset')
    try:
        data = json.loads(text)
        if (not isinstance(data,dict) or set(data) != {'version','provider_id','source_kind','source_reference','retrieved_at','asset',
                'market_type','period_seconds','account_context','authorization','feed_freshness','candles'} or data['version'] != 1 or
                not isinstance(data['candles'],list) or not 1 <= len(data['candles']) <= 500): raise ValueError('invalid dataset schema')
        scope = MarketScope(data['asset'],data['market_type'],data['period_seconds'],data['account_context'])
        retrieved = datetime.fromisoformat(data['retrieved_at'])
        closure = 'IMPORTED_CLOSURE_UNVERIFIED' if data['provider_id'] == 'local-csv-v1' else 'PROVIDER_CLOSURE_NOT_VERIFIED'
        candles = []
        for row in data['candles']:
            if not isinstance(row,list) or len(row) != 6 or not all(isinstance(v,str) for v in row): raise ValueError('invalid dataset row')
            candles.append(Candle(row[0],scope,datetime.fromisoformat(row[1]),*(Decimal(v) for v in row[2:]),
                data['provider_id'],data['source_kind'],retrieved,data['source_reference'],EvidenceState.VALIDATED,
                closure,data['authorization'],data['feed_freshness']))
        batch = AdapterBatch(data['provider_id'],scope,data['source_kind'],data['source_reference'],retrieved,EvidenceState.VALIDATED,
            tuple(candles),(),data['authorization'],data['feed_freshness'])
        if encode_batch(batch) != text: raise ValueError('noncanonical dataset')
        return batch
    except (TypeError, KeyError, ArithmeticError, OverflowError, RecursionError, ValueError) as exc:
        raise ValueError('corrupt or invalid dataset') from exc


class ResearchDatasetHistory:
    """Version 1 separate SQLite database. No implicit migrations or eviction."""
    def __init__(self, path):
        self.path = _private_file(path)
        self.lock = threading.Lock()
        with closing(self._connect()) as db, db:
            # DDL and version updates must commit or roll back together.
            db.execute('BEGIN IMMEDIATE')
            version = db.execute('PRAGMA user_version').fetchone()[0]
            if version == 0:
                if db.execute("SELECT name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall():
                    raise ValueError('unrecognized database; refusing migration')
                db.execute('CREATE TABLE datasets (id TEXT PRIMARY KEY NOT NULL, account TEXT NOT NULL, asset TEXT NOT NULL, market TEXT NOT NULL, period INTEGER NOT NULL, source TEXT NOT NULL, recorded_at REAL NOT NULL, payload TEXT NOT NULL, checksum TEXT NOT NULL)')
                db.execute('PRAGMA user_version=1')
            elif version != 1:
                raise ValueError('unsupported dataset schema version')
            objects = db.execute("SELECT type,name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
            cols = [(r[1],r[2],r[3],r[5]) for r in db.execute('PRAGMA table_info(datasets)').fetchall()]
            expected = [('id','TEXT',1,1),('account','TEXT',1,0),('asset','TEXT',1,0),('market','TEXT',1,0),
                        ('period','INTEGER',1,0),('source','TEXT',1,0),('recorded_at','REAL',1,0),('payload','TEXT',1,0),('checksum','TEXT',1,0)]
            if objects != [('table','datasets')] or cols != expected: raise ValueError('unexpected dataset schema')
            if db.execute('PRAGMA quick_check').fetchall() != [('ok',)]: raise ValueError('dataset integrity check failed')
            rows = db.execute('SELECT id,account,asset,market,period,source,recorded_at,payload,checksum FROM datasets LIMIT ?', (MAX_DATASETS+1,)).fetchall()
            if len(rows) > MAX_DATASETS: raise ValueError('too many datasets')
            for row in rows: self._read_row(row)

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=2)
        db.execute('PRAGMA trusted_schema=OFF')
        return db

    @staticmethod
    def _read_row(row):
        ident, account, asset, market, period, source, recorded, payload, checksum = row
        if (not isinstance(ident,str) or not isinstance(checksum,str) or
            not isinstance(payload,str) or len(payload)>MAX_PAYLOAD or _digest(payload) != checksum or
            type(recorded) not in (float,int) or not 0 <= recorded <= 253402300799): raise ValueError('corrupt dataset')
        batch = decode_batch(payload)
        if _dataset_id(payload) != ident: raise ValueError('corrupt dataset identity')
        if (account,asset,market,period,source) != (batch.scope.account_context,batch.scope.asset,batch.scope.market_type,batch.scope.period_seconds,batch.source_kind):
            raise ValueError('corrupt dataset scope')
        return batch

    def record_many(self, batches, *, now=None):
        if not isinstance(batches,(list,tuple)) or not 1 <= len(batches) <= 2: raise ValueError('one or two datasets required')
        now = time.time() if now is None else now
        if type(now) not in (float,int) or not 0 <= now <= 253402300799: raise ValueError('invalid recording time')
        items = [(batch,encode_batch(batch)) for batch in batches]
        ids = [_dataset_id(text) for _,text in items]
        with self.lock, closing(self._connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            count = db.execute('SELECT COUNT(*) FROM datasets').fetchone()[0]
            for (batch,text), ident in zip(items,ids):
                existing = db.execute('SELECT id,account,asset,market,period,source,recorded_at,payload,checksum FROM datasets WHERE id=?', (ident,)).fetchone()
                if existing:
                    self._read_row(existing)
                    old_data, new_data = json.loads(existing[7]), json.loads(text)
                    del old_data['retrieved_at']; del new_data['retrieved_at']
                    if old_data != new_data: raise ValueError('conflicting immutable dataset')
                    continue
                if count >= MAX_DATASETS: raise ValueError('dataset capacity reached; no automatic deletion')
                s = batch.scope
                db.execute('INSERT INTO datasets VALUES (?,?,?,?,?,?,?,?,?)',
                    (ident,s.account_context,s.asset,s.market_type,s.period_seconds,batch.source_kind,now,text,_digest(text)))
                count += 1
        return ids

    def get(self, ident, account):
        if not isinstance(ident,str) or len(ident)!=64 or any(c not in '0123456789abcdef' for c in ident) or account not in ('DEMO','REAL','UNKNOWN'):
            raise ValueError('invalid dataset selection')
        with self.lock, closing(self._connect()) as db:
            row = db.execute('SELECT id,account,asset,market,period,source,recorded_at,payload,checksum FROM datasets WHERE id=? AND account=?',(ident,account)).fetchone()
        if row is None: raise ValueError('dataset not found in scope')
        return self._read_row(row)

    def recent(self, account):
        if account not in ('DEMO','REAL','UNKNOWN'): raise ValueError('explicit account scope required')
        with self.lock, closing(self._connect()) as db:
            rows = db.execute('SELECT id,account,asset,market,period,source,recorded_at,payload,checksum FROM datasets WHERE account=? ORDER BY recorded_at DESC,id DESC LIMIT ?', (account,MAX_DATASETS)).fetchall()
        result = []
        for row in rows:
            batch = self._read_row(row)
            result.append({'id':row[0], 'account_context_claim':account, 'asset':batch.scope.asset, 'market_type':batch.scope.market_type,
                'period_seconds':batch.scope.period_seconds, 'source_kind':batch.source_kind, 'source_reference':batch.source_reference,
                'retrieved_at':batch.retrieved_at.isoformat(), 'recorded_at':row[6], 'candle_count':len(batch.candles), 'decision':'BLOCK'})
        return result

    def replay(self, ident, account, context_id=None, horizon_seconds=300):
        first = self.get(ident,account)
        context = self.get(context_id,account) if context_id else None
        return replay_batch(first,context=context,horizon_seconds=horizon_seconds)
