"""Prepared, separate SQLite live-evidence boundary; no issuer is configured.

This version cannot accept any candle or correction. Its schema is reserved
for a future separately reviewed verifier; a non-empty database is rejected at
open and snapshot, not promoted to trusted data. No research database migration.
"""
from contextlib import closing
import sqlite3
import threading

if __package__:
    from .detection_history import _private_file
    from .live_source import inspect_claim, AdmissionResult
else:
    from detection_history import _private_file
    from live_source import inspect_claim, AdmissionResult


SCHEMA = {
    ('table','verified_candles'): '''CREATE TABLE verified_candles (
        source_id TEXT NOT NULL, candle_id TEXT NOT NULL, account_ref TEXT NOT NULL,
        account_context TEXT NOT NULL, asset TEXT NOT NULL, market_type TEXT NOT NULL,
        period_seconds INTEGER NOT NULL, market_start TEXT NOT NULL,
        payload TEXT NOT NULL, evidence_digest TEXT NOT NULL,
        PRIMARY KEY(source_id,candle_id),
        UNIQUE(source_id,account_ref,account_context,asset,market_type,period_seconds,market_start))''',
    ('table','corrections'): '''CREATE TABLE corrections (
        correction_id TEXT PRIMARY KEY NOT NULL, source_id TEXT NOT NULL, candle_id TEXT NOT NULL,
        revision INTEGER NOT NULL CHECK(revision > 0), payload TEXT NOT NULL, evidence_digest TEXT NOT NULL,
        UNIQUE(source_id,candle_id,revision),
        FOREIGN KEY(source_id,candle_id) REFERENCES verified_candles(source_id,candle_id))''',
    ('trigger','verified_candles_no_update'): "CREATE TRIGGER verified_candles_no_update BEFORE UPDATE ON verified_candles BEGIN SELECT RAISE(ABORT,'immutable candle'); END",
    ('trigger','verified_candles_no_delete'): "CREATE TRIGGER verified_candles_no_delete BEFORE DELETE ON verified_candles BEGIN SELECT RAISE(ABORT,'immutable candle'); END",
    ('trigger','corrections_no_update'): "CREATE TRIGGER corrections_no_update BEFORE UPDATE ON corrections BEGIN SELECT RAISE(ABORT,'immutable correction'); END",
    ('trigger','corrections_no_delete'): "CREATE TRIGGER corrections_no_delete BEFORE DELETE ON corrections BEGIN SELECT RAISE(ABORT,'immutable correction'); END",
}


class VerifiedLiveStore:
    """Version 1 empty-only schema, with hardcoded deny-all write methods."""
    def __init__(self, path):
        self.path = _private_file(path)
        self.lock = threading.Lock()
        with closing(self._connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            version = db.execute('PRAGMA user_version').fetchone()[0]
            if version == 0:
                if db.execute("SELECT name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall():
                    raise ValueError('unrecognized live database; refusing migration')
                for sql in SCHEMA.values(): db.execute(sql)
                db.execute('PRAGMA user_version=1')
            elif version != 1: raise ValueError('unsupported live database version')
            self._validate(db)

    def _connect(self):
        db = sqlite3.connect(self.path,timeout=2)
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('PRAGMA foreign_keys=ON')
        return db

    @staticmethod
    def _validate(db):
        if db.execute('PRAGMA user_version').fetchone()[0] != 1: raise ValueError('unsupported live database version')
        if db.execute('PRAGMA quick_check').fetchall() != [('ok',)]: raise ValueError('live database integrity failure')
        objects = {(row[0],row[1]):row[2] for row in db.execute("SELECT type,name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'")}
        if objects != SCHEMA: raise ValueError('unexpected live database schema')
        if db.execute('SELECT 1 FROM verified_candles LIMIT 1').fetchone() or db.execute('SELECT 1 FROM corrections LIMIT 1').fetchone():
            raise ValueError('live data cannot be authenticated by the unconfigured issuer policy')
        if db.execute('PRAGMA foreign_key_check').fetchall(): raise ValueError('live database foreign-key failure')

    def status(self):
        with self.lock, closing(self._connect()) as db:
            self._validate(db)
        return {'state':'BLOCKED','candles':0,'corrections':0,'reason':'NO_APPROVED_VERIFIED_ISSUER','decision':'WAIT'}

    def record(self, claim, request, *, now):
        # This version cannot issue or accept an admitted-candle capability.
        # No SQLite INSERT exists on this path, even for plausible source claims.
        result = inspect_claim(claim,request,now=now)
        return AdmissionResult(result.state,result.reasons + ('VERIFIED_LIVE_STORAGE_DISABLED',))

    def record_correction(self, claim, request, *, now):
        result = inspect_claim(claim,request,now=now)
        return AdmissionResult(result.state,result.reasons + ('NO_VERIFIED_ORIGINAL_OR_CORRECTION_ISSUER',))
