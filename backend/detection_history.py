"""Opt-in, bounded, private SQLite history of parsed *unverified* detections.

Never stores screen text, credentials, prices, signals, trades or account data.
"""
from contextlib import closing
import os
import math
import re
from pathlib import Path
import sqlite3
import stat
import threading
import time

MAX_RECORDS = 1000
MAX_AGE = 30 * 24 * 3600


def _private_file(path):
    path = Path(path)
    info = path.parent.stat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError('history directory must be owned by this user and private')
    flags = os.O_CREAT | os.O_RDWR | getattr(os, 'O_NOFOLLOW', 0)
    fd = os.open(path, flags, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError('history file must be a private regular file owned by this user')
    finally:
        os.close(fd)
    return path


class DetectionHistory:
    def __init__(self, path):
        self.path = _private_file(path)
        self.lock = threading.Lock()
        with closing(self._connect()) as db, db:
            version = db.execute('PRAGMA user_version').fetchone()[0]
            if version > 1:
                raise ValueError('unsupported database version')
            if version == 0:
                existing = db.execute("SELECT name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
                if existing:
                    raise ValueError('unrecognized existing database; refusing migration')
                db.execute('CREATE TABLE observations (id INTEGER PRIMARY KEY, observed_at REAL NOT NULL, asset TEXT NOT NULL, market_type TEXT NOT NULL)')
                db.execute('PRAGMA user_version = 1')
            objects = db.execute("SELECT type, name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
            columns = db.execute('PRAGMA table_info(observations)').fetchall()
            expected = [('id', 'INTEGER', 0, 1), ('observed_at', 'REAL', 1, 0),
                        ('asset', 'TEXT', 1, 0), ('market_type', 'TEXT', 1, 0)]
            if objects != [('table', 'observations')] or [(r[1], r[2], r[3], r[5]) for r in columns] != expected:
                raise ValueError('unexpected database schema')

    def _connect(self):
        return sqlite3.connect(self.path, timeout=2)

    def record(self, timestamp, asset, market_type, now):
        with self.lock, closing(self._connect()) as db, db:
            db.execute('INSERT INTO observations(observed_at, asset, market_type) VALUES (?, ?, ?)',
                       (timestamp, asset, market_type))
            db.execute('DELETE FROM observations WHERE observed_at < ?', (now - MAX_AGE,))
            db.execute('DELETE FROM observations WHERE id NOT IN (SELECT id FROM observations ORDER BY id DESC LIMIT ?)', (MAX_RECORDS,))

    def recent(self, limit=30):
        if not isinstance(limit, int) or not 1 <= limit <= 100:
            raise ValueError('invalid history limit')
        with self.lock, closing(self._connect()) as db:
            rows = db.execute('SELECT observed_at, asset, market_type FROM observations WHERE observed_at >= ? ORDER BY id DESC LIMIT ?', (time.time() - MAX_AGE, limit)).fetchall()
        return [{'observed_at': stamp, 'asset': asset, 'market_type': kind, 'status': 'UNVERIFIED'}
                for stamp, asset, kind in rows]


class WaitDecisionHistory:
    """Separate opt-in private database for WAIT lifecycle transitions only.

    No prices, OCR text, screenshots, broker outcomes, trading signals or
    account data. Repeated state transitions for the same ID are rejected.
    """
    REASONS = {'WAIT': frozenset(('MARKET_UNKNOWN', 'UNVERIFIED_EVIDENCE', 'EVIDENCE_UNAVAILABLE')),
               'INVALIDATED': frozenset(('MARKET_CHANGED', 'REVISION_CHANGED', 'CLOCK_CHANGED')),
               'EXPIRED': frozenset(('EVIDENCE_EXPIRED',))}

    def __init__(self, path):
        self.path = _private_file(path)
        self.lock = threading.Lock()
        with closing(self._connect()) as db, db:
            version = db.execute('PRAGMA user_version').fetchone()[0]
            if version > 1:
                raise ValueError('unsupported decision database version')
            if version == 0:
                if db.execute("SELECT name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall():
                    raise ValueError('unrecognized existing database; refusing migration')
                db.execute('CREATE TABLE wait_events (id INTEGER PRIMARY KEY, decision_id TEXT NOT NULL, '
                           'at REAL NOT NULL, state TEXT NOT NULL, reason TEXT NOT NULL, generation INTEGER NOT NULL, '
                           'revision INTEGER NOT NULL, asset TEXT NOT NULL, market_type TEXT NOT NULL, '
                           'expires_at REAL NOT NULL, UNIQUE(decision_id, state))')
                db.execute('PRAGMA user_version = 1')
            objects = db.execute("SELECT type, name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
            cols = db.execute('PRAGMA table_info(wait_events)').fetchall()
            expected = [('id','INTEGER',0,1), ('decision_id','TEXT',1,0), ('at','REAL',1,0),
                        ('state','TEXT',1,0), ('reason','TEXT',1,0), ('generation','INTEGER',1,0),
                        ('revision','INTEGER',1,0), ('asset','TEXT',1,0), ('market_type','TEXT',1,0),
                        ('expires_at','REAL',1,0)]
            if objects != [('table','wait_events')] or [(r[1],r[2],r[3],r[5]) for r in cols] != expected:
                raise ValueError('unexpected decision database schema')
            # Verify the duplicate prevention constraint exists on reopened DBs.
            indexes = db.execute('PRAGMA index_list(wait_events)').fetchall()
            unique_columns = [tuple(row[2] for row in db.execute('PRAGMA index_info("' + idx[1].replace('"', '""') + '")'))
                              for idx in indexes if idx[2] == 1]
            if ('decision_id', 'state') not in unique_columns:
                raise ValueError('missing decision uniqueness constraint')

    def _connect(self):
        return sqlite3.connect(self.path, timeout=2)

    def record_decision(self, event, now):
        keys = {'decision_id','at','state','reason','generation','revision','asset','market_type','expires_at'}
        if not isinstance(event, dict) or set(event) != keys:
            raise ValueError('invalid decision record')
        decision_id, state, reason = event['decision_id'], event['state'], event['reason']
        if (not isinstance(decision_id, str) or re.fullmatch(r'[0-9a-f]{32}', decision_id) is None or
                not isinstance(state, str) or state not in self.REASONS or not isinstance(reason, str) or reason not in self.REASONS[state] or
                any(type(event[k]) is not int or not 0 <= event[k] <= 2**53 for k in ('generation','revision')) or
                any(type(x) not in (int, float) or not math.isfinite(x) for x in (event['at'], event['expires_at'], now)) or
                not isinstance(event['asset'], str) or (event['asset'] and re.fullmatch(r'[A-Z]{3}/[A-Z]{3,4}', event['asset']) is None) or
                event['market_type'] not in ('NORMAL','OTC','UNKNOWN') or
                (not event['asset']) != (event['market_type'] == 'UNKNOWN')):
            raise ValueError('invalid decision record')
        if event['at'] != now or (state == 'WAIT' and event['expires_at'] < event['at']):
            raise ValueError('invalid decision time')
        with self.lock, closing(self._connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            prior = db.execute('SELECT at,state,generation,revision,asset,market_type,expires_at FROM wait_events '
                               'WHERE decision_id = ? ORDER BY id', (decision_id,)).fetchall()
            if state == 'WAIT':
                if prior:
                    raise ValueError('duplicate decision')
            else:
                if len(prior) != 1 or prior[0][1] != 'WAIT':
                    raise ValueError('invalid decision transition')
                previous = prior[0]
                if tuple(event[k] for k in ('generation','revision','asset','market_type','expires_at')) != previous[2:]:
                    raise ValueError('decision identity changed')
                if event['at'] < previous[0] and reason != 'CLOCK_CHANGED':
                    raise ValueError('out-of-order decision transition')
                if state == 'EXPIRED' and event['at'] <= event['expires_at']:
                    raise ValueError('decision has not expired')
            db.execute('INSERT INTO wait_events(decision_id,at,state,reason,generation,revision,asset,market_type,expires_at) '
                       'VALUES (?,?,?,?,?,?,?,?,?)', tuple(event[k] for k in ('decision_id','at','state','reason','generation',
                                                                              'revision','asset','market_type','expires_at')))
            # Retain or remove an entire decision's transitions together. Removing
            # individual rows could leave an orphan terminal event that looks like
            # a complete audit trail but no longer has its originating WAIT.
            db.execute('DELETE FROM wait_events WHERE decision_id IN '
                       '(SELECT decision_id FROM wait_events GROUP BY decision_id HAVING MAX(at) < ?)',
                       (now - MAX_AGE,))
            while db.execute('SELECT COUNT(*) FROM wait_events').fetchone()[0] > MAX_RECORDS:
                db.execute('DELETE FROM wait_events WHERE decision_id = '
                           '(SELECT decision_id FROM wait_events GROUP BY decision_id ORDER BY MIN(id) LIMIT 1)')

    def recent(self, limit=30):
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError('invalid history limit')
        with self.lock, closing(self._connect()) as db:
            rows = db.execute('SELECT decision_id,at,state,reason,generation,revision,asset,market_type,expires_at '
                              'FROM wait_events WHERE at >= ? ORDER BY id DESC LIMIT ?', (time.time() - MAX_AGE, limit)).fetchall()
        fields = ('decision_id','at','state','reason','generation','revision','asset','market_type','expires_at')
        return [dict(zip(fields, row)) for row in rows]
