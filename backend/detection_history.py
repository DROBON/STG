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


class ScreenDiagnosticHistory:
    """Opt-in UNKNOWN-account diagnostic transitions only, not candle history.

    No prices, candidate references, segment IDs, OCR, images or signals. A
    transaction suppresses repeated adjacent states, including after restart.
    """
    REASONS = {
        'UNANCHORED': frozenset(('FIRST_DELIVERED_FRAME','CONSECUTIVE_CLIENT_CLAIMS','DELIVERY_GAP','SEGMENT_OR_CONTEXT_CHANGED')),
        'UNKNOWN': frozenset(('NO_ASSOCIATION_CLAIM','INVALID_GEOMETRY')),
        'UNAVAILABLE': frozenset(('NO_OBSERVATION','AWAITING_FRAME','MARKET_REVISION_CHANGED','INVALID_CLAIM',
                                  'STALE_OR_REPLAYED_FRAME','CHART_CONTEXT_CHANGED','INVALID_ASSOCIATION',
                                  'INVALID_ESTIMATE','STOPPED_OR_RETIRED','LEASE_STALE_OR_REVOKED','FRAME_STALE')),
    }

    def __init__(self, path):
        self.path = _private_file(path)
        self.lock = threading.Lock()
        with closing(self._connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            version = db.execute('PRAGMA user_version').fetchone()[0]
            if version == 0:
                if db.execute("SELECT name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall():
                    raise ValueError('unrecognized diagnostic database')
                db.execute('CREATE TABLE screen_events (id INTEGER PRIMARY KEY, at REAL NOT NULL, asset TEXT NOT NULL, '
                           'market_type TEXT NOT NULL, account_context TEXT NOT NULL, state TEXT NOT NULL, reason TEXT NOT NULL)')
                db.execute('PRAGMA user_version=1')
            elif version != 1:
                raise ValueError('unsupported diagnostic database version')
            objects = db.execute("SELECT type,name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
            cols = db.execute('PRAGMA table_info(screen_events)').fetchall()
            expected = [('id','INTEGER',0,1), ('at','REAL',1,0), ('asset','TEXT',1,0),
                        ('market_type','TEXT',1,0), ('account_context','TEXT',1,0), ('state','TEXT',1,0), ('reason','TEXT',1,0)]
            if objects != [('table','screen_events')] or [(r[1],r[2],r[3],r[5]) for r in cols] != expected:
                raise ValueError('unexpected diagnostic database schema')

    def _connect(self):
        return sqlite3.connect(self.path, timeout=2)

    def record(self, at, asset, market_type, state, reason):
        if (type(at) not in (int, float) or not math.isfinite(at) or at <= 0 or
            not isinstance(asset, str) or re.fullmatch(r'[A-Z]{3}/[A-Z]{3,4}', asset) is None or
            market_type != 'NORMAL' or not isinstance(state, str) or state not in self.REASONS or
            not isinstance(reason, str) or reason not in self.REASONS[state]):
            raise ValueError('invalid screen diagnostic')
        with self.lock, closing(self._connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            last = db.execute('SELECT at,asset,market_type,account_context,state,reason FROM screen_events ORDER BY id DESC LIMIT 1').fetchone()
            if last and at < last[0]:
                raise ValueError('out-of-order screen diagnostic')
            if last and last[1:] == (asset, market_type, 'UNKNOWN', state, reason):
                return False
            db.execute('INSERT INTO screen_events(at,asset,market_type,account_context,state,reason) VALUES (?,?,?,?,?,?)',
                       (at, asset, market_type, 'UNKNOWN', state, reason))
            db.execute('DELETE FROM screen_events WHERE at < ?', (at - MAX_AGE,))
            db.execute('DELETE FROM screen_events WHERE id NOT IN (SELECT id FROM screen_events ORDER BY id DESC LIMIT ?)', (MAX_RECORDS,))
            return True

    def recent(self, limit=30):
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError('invalid history limit')
        with self.lock, closing(self._connect()) as db:
            rows = db.execute('SELECT at,asset,market_type,account_context,state,reason FROM screen_events '
                              'WHERE at >= ? ORDER BY id DESC LIMIT ?', (time.time() - MAX_AGE, limit)).fetchall()
        for at, asset, market, account, state, reason in rows:
            if (type(at) not in (int, float) or not math.isfinite(at) or at <= 0 or
                not isinstance(asset, str) or re.fullmatch(r'[A-Z]{3}/[A-Z]{3,4}', asset) is None or
                market != 'NORMAL' or account != 'UNKNOWN' or not isinstance(state, str) or state not in self.REASONS or
                not isinstance(reason, str) or reason not in self.REASONS[state]):
                raise ValueError('invalid stored screen diagnostic')
        return [dict(zip(('at','asset_claim','market_type_claim','account_context','state','reason'), row),
                     classification='UNVERIFIED_DIAGNOSTIC', decision='BLOCK') for row in rows]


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


class ResearchOutcomeHistory:
    """Optional private research-only outcome summaries, never broker outcomes.

    The sole writer consumes the in-process CSV research result. It stores no
    raw CSV, prices, screenshots, account information or directional signals.
    Digest is a reproducibility identifier, NOT source authentication. There is
    intentionally no writer for VERIFIED_BROKER_OUTCOME or screenshot wins.
    """
    CATEGORIES = frozenset(('VERIFIED_BROKER_OUTCOME', 'UNVERIFIED_OBSERVATION',
                            'HYPOTHETICAL_BACKTEST', 'UNKNOWN_OUTCOME'))

    def __init__(self, path):
        self.path = _private_file(path)
        self.lock = threading.Lock()
        with closing(self._connect()) as db, db:
            version = db.execute('PRAGMA user_version').fetchone()[0]
            if version > 2:
                raise ValueError('unsupported outcome database version')
            if version == 0:
                if db.execute("SELECT name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall():
                    raise ValueError('unrecognized outcome database')
                db.execute('CREATE TABLE research_outcomes (id INTEGER PRIMARY KEY, record_key TEXT NOT NULL UNIQUE, '
                           'recorded_at REAL NOT NULL, input_digest TEXT NOT NULL, asset TEXT NOT NULL, market_type TEXT NOT NULL, '
                           'period_seconds INTEGER NOT NULL, fold_index INTEGER NOT NULL, test_start INTEGER NOT NULL, '
                           'test_end INTEGER NOT NULL, correct INTEGER NOT NULL, incorrect INTEGER NOT NULL, draw INTEGER NOT NULL, '
                           'record_digest TEXT NOT NULL)')
                db.execute('PRAGMA user_version = 1')
            cols = db.execute('PRAGMA table_info(research_outcomes)').fetchall()
            expected = [('id','INTEGER',0,1), ('record_key','TEXT',1,0), ('recorded_at','REAL',1,0),
                        ('input_digest','TEXT',1,0), ('asset','TEXT',1,0), ('market_type','TEXT',1,0),
                        ('period_seconds','INTEGER',1,0), ('fold_index','INTEGER',1,0), ('test_start','INTEGER',1,0),
                        ('test_end','INTEGER',1,0), ('correct','INTEGER',1,0), ('incorrect','INTEGER',1,0), ('draw','INTEGER',1,0), ('record_digest','TEXT',1,0)]
            if version == 2:
                expected.append(('account_context','TEXT',1,0))
            objects = db.execute("SELECT type,name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
            if objects != [('table','research_outcomes')] or [(r[1],r[2],r[3],r[5]) for r in cols] != expected:
                raise ValueError('unexpected outcome database schema')
            indexes = db.execute('PRAGMA index_list(research_outcomes)').fetchall()
            unique = [tuple(row[2] for row in db.execute('PRAGMA index_info("' + i[1].replace('"','""') + '")'))
                      for i in indexes if i[2] == 1]
            if ('record_key',) not in unique:
                raise ValueError('missing outcome uniqueness constraint')
            # Migrate only the validated original schema; old records have unknown
            # account context and can never be counted as demo or real.
            if version < 2:
                db.execute("ALTER TABLE research_outcomes ADD COLUMN account_context TEXT NOT NULL DEFAULT 'UNKNOWN'")
                db.execute('PRAGMA user_version = 2')

    def _connect(self):
        return sqlite3.connect(self.path, timeout=2)

    @staticmethod
    def _digest(fields):
        import hashlib
        import json
        return hashlib.sha256(json.dumps(fields, ensure_ascii=True, separators=(',', ':'), allow_nan=False).encode('ascii')).hexdigest()

    def record_research(self, report, now):
        import hashlib
        import json
        if type(now) not in (int, float) or not math.isfinite(now) or now < 0 or not isinstance(report, dict):
            raise ValueError('invalid outcome time or report')
        digest, asset, market = report.get('input_utf8_sha256'), report.get('asset_claim'), report.get('market_type_claim')
        period, walk = report.get('timeframe_seconds'), report.get('candle_walk_forward')
        account = report.get('account_context', 'UNKNOWN')
        if (report.get('engine_version') != 'candle-research-0.1' or report.get('signal') != 'BLOCK' or report.get('source_status') != 'UNVERIFIED_IMPORT' or
            report.get('research_only') is not True or not isinstance(digest, str) or re.fullmatch(r'[0-9a-f]{64}', digest) is None or
            not isinstance(asset, str) or re.fullmatch(r'[A-Z]{3}/[A-Z]{3,4}', asset) is None or
            account not in ('UNKNOWN', 'DEMO', 'REAL') or (account != 'UNKNOWN' and market != 'NORMAL') or
            market not in ('NORMAL', 'OTC') or report.get('engine_id') != ('REAL_RESEARCH' if market == 'NORMAL' else 'OTC_RESEARCH') or
            type(period) is not int or not 1 <= period <= 86400 or not isinstance(walk, dict) or
            not isinstance(walk.get('folds'), list) or len(walk['folds']) > 200):
            raise ValueError('invalid research outcome')
        rows = []
        for index, fold in enumerate(walk['folds']):
            if not isinstance(fold, dict) or not isinstance(fold.get('test_hypothetical'), dict):
                raise ValueError('invalid research fold')
            interval, counts = fold.get('test_record_indices'), fold['test_hypothetical']
            if (not isinstance(interval, list) or len(interval) != 2 or
                any(type(x) is not int or not 0 <= x < 2000 for x in interval) or interval[1] < interval[0] or
                any(type(counts.get(k)) is not int or not 0 <= counts[k] <= 2000 for k in ('eligible','correct','incorrect','draw')) or
                counts['correct'] + counts['incorrect'] + counts['draw'] != counts['eligible'] or
                counts['eligible'] > interval[1] - interval[0] + 1):
                raise ValueError('invalid outcome counts')
            # Include method version and fold bounds: no collisions across engines/markets.
            fold_hash = hashlib.sha256(json.dumps(fold, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')).hexdigest()
            identity = f'candle-walk-forward-v1|{digest}|{asset}|{market}|{period}|{index}|{fold_hash}'
            if account != 'UNKNOWN': identity += f'|account={account}'
            key = hashlib.sha256(identity.encode('ascii')).hexdigest()
            row = (key, float(now), digest, asset, market, period, index, *interval,
                   counts['correct'], counts['incorrect'], counts['draw'])
            checksum = self._digest(row if account == 'UNKNOWN' else (*row, account))
            rows.append((*row, checksum, account))
        with self.lock, closing(self._connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            db.executemany('INSERT OR IGNORE INTO research_outcomes(record_key,recorded_at,input_digest,asset,market_type,'
                           'period_seconds,fold_index,test_start,test_end,correct,incorrect,draw,record_digest,account_context) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)', rows)
            inserted = db.total_changes
            db.execute('DELETE FROM research_outcomes WHERE recorded_at < ?', (now - MAX_AGE,))
            db.execute('DELETE FROM research_outcomes WHERE id NOT IN (SELECT id FROM research_outcomes ORDER BY id DESC LIMIT ?)', (MAX_RECORDS,))
        return {'inserted': inserted, 'existing': len(rows) - inserted}

    def recent(self, limit=30, category=None, account_context='UNKNOWN'):
        # The default is the legacy UNKNOWN partition, never all accounts.
        # A caller must explicitly select one partition for every read.
        if (type(limit) is not int or not 1 <= limit <= 100 or (category is not None and category not in self.CATEGORIES) or
                account_context not in ('UNKNOWN', 'DEMO', 'REAL')):
            raise ValueError('invalid outcome filter')
        if category is not None and category != 'HYPOTHETICAL_BACKTEST':
            return []  # No authenticated broker or observational outcome producer exists.
        now = time.time()
        with self.lock, closing(self._connect()) as db:
            rows = db.execute('SELECT record_key,recorded_at,input_digest,asset,market_type,period_seconds,fold_index,test_start,test_end,correct,incorrect,draw,record_digest '
                              ' ,account_context FROM research_outcomes WHERE recorded_at >= ? AND account_context = ? ORDER BY id DESC LIMIT ?',
                              (now - MAX_AGE, account_context, limit)).fetchall()
        fields = ('recorded_at','input_sha256','asset_claim','market_type_claim','period_seconds','fold_index','test_start','test_end','correct','incorrect','draw')
        result = []
        for row in rows:
            key, stamp, digest, asset, market, period, fold, start, end, correct, incorrect, draw, checksum, account = row
            if (not isinstance(key, str) or re.fullmatch(r'[0-9a-f]{64}', key) is None or
                type(stamp) not in (int, float) or not math.isfinite(stamp) or not 0 <= stamp <= now or
                not isinstance(digest, str) or re.fullmatch(r'[0-9a-f]{64}', digest) is None or
                not isinstance(asset, str) or re.fullmatch(r'[A-Z]{3}/[A-Z]{3,4}', asset) is None or
                market not in ('NORMAL', 'OTC') or type(period) is not int or not 1 <= period <= 86400 or
                any(type(v) is not int or not 0 <= v < 2000 for v in (fold,start,end,correct,incorrect,draw)) or
                end < start or correct + incorrect + draw > end - start + 1 or
                account not in ('UNKNOWN', 'DEMO', 'REAL') or (account != 'UNKNOWN' and market != 'NORMAL') or
                not isinstance(checksum, str) or checksum != self._digest(row[:-2] if account == 'UNKNOWN' else (*row[:-2], account))):
                raise ValueError('corrupt research outcome')
            result.append({**dict(zip(fields, row[1:-2])), 'account_context':account, 'classification':'HYPOTHETICAL_BACKTEST',
                           'source_identity':'USER_CSV_UNVERIFIED', 'verification':'NOT_AUTHENTICATED',
                           'integrity':'LOCAL_CHECKSUM_NOT_AUTHENTICATION', 'method':'candle-walk-forward-v1', 'broker_outcome':False})
        return result


class EarlyResearchHistory:
    """Opt-in immutable offline hypotheses, never live signals or outcomes.

    Each account claim is a separate read partition. Snapshot payload excludes
    future-derived hypothetical outcomes; recording cannot alter live WAIT.
    """
    def __init__(self, path):
        self.path = _private_file(path)
        self.lock = threading.Lock()
        import hashlib
        import json
        with closing(sqlite3.connect(self.path, timeout=2)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            version = db.execute('PRAGMA user_version').fetchone()[0]
            if version == 0:
                if db.execute("SELECT name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall():
                    raise ValueError('unrecognized early history database')
                db.execute('CREATE TABLE early_hypotheses (id TEXT PRIMARY KEY NOT NULL, account TEXT NOT NULL, '
                           'recorded_at REAL NOT NULL, payload TEXT NOT NULL, checksum TEXT NOT NULL)')
            elif version not in (1, 2):
                raise ValueError('unsupported early history version')
            objects = set(db.execute("SELECT type,name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall())
            expected_objects = {('table','early_hypotheses')} if version < 2 else {('table','early_hypotheses'), ('table','early_events')}
            cols = db.execute('PRAGMA table_info(early_hypotheses)').fetchall()
            expected = [('id','TEXT',1,1), ('account','TEXT',1,0), ('recorded_at','REAL',1,0),
                        ('payload','TEXT',1,0), ('checksum','TEXT',1,0)]
            if objects != expected_objects or [(r[1],r[2],r[3],r[5]) for r in cols] != expected:
                raise ValueError('unexpected early history schema')
            if version < 2:
                db.execute('CREATE TABLE early_events (prediction_id TEXT NOT NULL, state TEXT NOT NULL, event_at TEXT NOT NULL, '
                           'reason TEXT NOT NULL, evidence_sha256 TEXT NOT NULL, PRIMARY KEY(prediction_id,state))')
                # Migrate existing immutable v1 records, without guessing any
                # later event or changing the recorded hypothesis payload.
                for ident, account, payload, checksum in db.execute('SELECT id,account,payload,checksum FROM early_hypotheses').fetchall():
                    try:
                        record = json.loads(payload)
                        if hashlib.sha256(payload.encode('ascii')).hexdigest() != checksum or self._validated(record, account) != payload or record['prediction_id'] != ident:
                            raise ValueError('corrupt existing early record')
                        db.execute('INSERT INTO early_events VALUES (?,?,?,?,?)', (ident,'CREATED',record['prediction_at'],
                                   'HYPOTHESIS_RECORDED', record['evidence']['input_prefix_sha256']))
                    except (ValueError, TypeError, UnicodeError, json.JSONDecodeError) as exc:
                        raise ValueError('cannot migrate corrupt early record') from exc
                db.execute('PRAGMA user_version = 2')
            event_cols = db.execute('PRAGMA table_info(early_events)').fetchall()
            event_expected = [('prediction_id','TEXT',1,1), ('state','TEXT',1,2), ('event_at','TEXT',1,0),
                              ('reason','TEXT',1,0), ('evidence_sha256','TEXT',1,0)]
            if [(r[1],r[2],r[3],r[5]) for r in event_cols] != event_expected:
                raise ValueError('unexpected early event schema')

    @staticmethod
    def _validated(record, account):
        import datetime as dt
        import hashlib
        import json
        from decimal import Decimal, InvalidOperation
        if __package__:
            from .candle_intelligence import PERSONAL_FOREX_CANDIDATES, PERSONAL_PERIODS
            from .early_research import MODEL, HORIZONS
        else:
            from candle_intelligence import PERSONAL_FOREX_CANDIDATES, PERSONAL_PERIODS
            from early_research import MODEL, HORIZONS
        if not isinstance(record, dict): raise ValueError('invalid early record')
        data = {k:v for k,v in record.items() if k not in ('outcome', 'lifecycle')}
        keys = {'prediction_id','account_context_claim','market_type_claim','asset_claim','period_seconds','prediction_at',
                'expiry','horizon_seconds','category','direction_hypothesis','classification','state','decision',
                'probability','calibration_status','model_version','evidence','invalidation'}
        evidence = data.get('evidence')
        evkeys = {'trend','momentum','formation','volatility','conflict','input_prefix_sha256','reference_close_claim','reference_source'}
        if (set(data) != keys or account not in ('DEMO','REAL') or data['account_context_claim'] != account or
            data['market_type_claim'] != 'NORMAL' or data['asset_claim'] not in PERSONAL_FOREX_CANDIDATES or
            type(data['period_seconds']) is not int or data['period_seconds'] not in PERSONAL_PERIODS or
            type(data['horizon_seconds']) is not int or data['horizon_seconds'] not in HORIZONS or
            data['horizon_seconds'] < data['period_seconds'] or data['horizon_seconds'] % data['period_seconds'] or
            data['category'] not in ('Early Bullish','Early Bearish') or
            data['direction_hypothesis'] != ('UP' if data['category'] == 'Early Bullish' else 'DOWN') or
            data['classification'] != 'HYPOTHETICAL_UNVERIFIED_IMPORT' or data['state'] != 'EXPERIMENTAL_RESEARCH_ONLY' or
            data['decision'] != 'BLOCK' or data['probability'] is not None or data['calibration_status'] != 'INSUFFICIENT_VALIDATION' or
            data['model_version'] != MODEL or not isinstance(data['invalidation'], str) or len(data['invalidation']) > 200 or
            not isinstance(evidence, dict) or set(evidence) != evkeys or
            evidence['trend'] != 'EMA_9_20_50_ORDER' or evidence['momentum'] != 'RSI_14' or
            evidence['formation'] != 'FOUR_OF_FIVE_AND_CURRENT_BODY' or evidence['volatility'] != 'NO_ABNORMAL_RANGE_FLAG' or
            evidence['conflict'] != 'NO_OPPOSING_PATTERN_CROSS' or evidence['reference_source'] != 'USER_CSV_UNVERIFIED' or
            not isinstance(evidence['input_prefix_sha256'], str) or re.fullmatch(r'[0-9a-f]{64}', evidence['input_prefix_sha256']) is None or
            not isinstance(evidence['reference_close_claim'], str) or len(evidence['reference_close_claim']) > 80):
            raise ValueError('invalid early context or evidence')
        try:
            price = Decimal(evidence['reference_close_claim'])
            start, expiry = (dt.datetime.fromisoformat(data[k]) for k in ('prediction_at','expiry'))
            if (not price.is_finite() or price <= 0 or start.tzinfo is None or expiry.tzinfo is None or
                    start.utcoffset() != dt.timedelta(0) or expiry.utcoffset() != dt.timedelta(0) or
                    (expiry - start).total_seconds() != data['horizon_seconds']):
                raise ValueError('invalid early time or price')
        except (ValueError, TypeError, OverflowError, InvalidOperation) as exc:
            raise ValueError('invalid early time or price') from exc
        identity = f"{MODEL}|{account}|{data['asset_claim']}|{data['period_seconds']}|{data['horizon_seconds']}|{evidence['input_prefix_sha256']}|{data['prediction_at']}|{data['direction_hypothesis']}"
        if data['prediction_id'] != hashlib.sha256(identity.encode('ascii')).hexdigest():
            raise ValueError('invalid early identity')
        return json.dumps(data, sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False)

    @staticmethod
    def _events(record):
        import datetime as dt
        lifecycle = record.get('lifecycle')
        if (not isinstance(lifecycle, dict) or set(lifecycle) != {'classification','events','status'} or
                lifecycle['classification'] != 'HISTORICAL_UNVERIFIED_REPLAY' or
                not isinstance(lifecycle['events'], list) or not 1 <= len(lifecycle['events']) <= 2):
            raise ValueError('invalid early lifecycle')
        events = lifecycle['events']
        for event in events:
            if (not isinstance(event, dict) or set(event) != {'state','event_at','reason','evidence_sha256'} or
                    not isinstance(event['evidence_sha256'], str) or re.fullmatch(r'[0-9a-f]{64}', event['evidence_sha256']) is None):
                raise ValueError('invalid early lifecycle event')
        first = events[0]
        if (first['state'] != 'CREATED' or first['event_at'] != record['prediction_at'] or
                first['reason'] != 'HYPOTHESIS_RECORDED' or first['evidence_sha256'] != record['evidence']['input_prefix_sha256']):
            raise ValueError('invalid early creation')
        expected_status = 'UNRESOLVED' if len(events) == 1 else events[-1]['state']
        if lifecycle['status'] != expected_status:
            raise ValueError('invalid early lifecycle status')
        if len(events) == 2:
            terminal = events[1]
            try:
                event_at = dt.datetime.fromisoformat(terminal['event_at'])
                start = dt.datetime.fromisoformat(record['prediction_at']); expiry = dt.datetime.fromisoformat(record['expiry'])
                if event_at.tzinfo is None or event_at.utcoffset() != dt.timedelta(0): raise ValueError('timezone required')
                if terminal['state'] == 'EXPIRED':
                    valid = terminal['reason'] == 'HORIZON_REACHED_IN_IMPORT' and event_at == expiry
                elif terminal['state'] == 'INVALIDATED':
                    valid = terminal['reason'] == 'PRESSURE_CONDITIONS_CHANGED' and start < event_at < expiry
                else:
                    valid = False
                if not valid: raise ValueError('invalid terminal transition')
            except (ValueError, TypeError, OverflowError) as exc:
                raise ValueError('invalid early terminal event') from exc
        return [(record['prediction_id'], e['state'], e['event_at'], e['reason'], e['evidence_sha256']) for e in events]

    def record_research(self, report, now):
        import hashlib
        if (not isinstance(report, dict) or type(now) not in (int,float) or not math.isfinite(now) or now < 0 or
                report.get('source_status') != 'UNVERIFIED_IMPORT' or report.get('signal') != 'BLOCK' or
                report.get('market_type_claim') != 'NORMAL' or report.get('engine_id') != 'REAL_RESEARCH' or
                report.get('account_context') not in ('DEMO','REAL')):
            raise ValueError('invalid early report')
        account = report['account_context']; early = report.get('early_research')
        if not isinstance(early, dict) or early.get('status') not in ('EXPERIMENTAL_UNVERIFIED','DISABLED_TIMEFRAME_MAPPING') or not isinstance(early.get('records'), list) or len(early['records']) > 500:
            raise ValueError('invalid early report')
        rows = []
        for record in early['records']:
            payload = self._validated(record, account)
            if (record['asset_claim'] != report.get('asset_claim') or record['period_seconds'] != report.get('timeframe_seconds')):
                raise ValueError('early report context mismatch')
            row = (record['prediction_id'], account, float(now), payload, hashlib.sha256(payload.encode('ascii')).hexdigest())
            rows.append((row, self._events(record)))
        inserted = 0
        with self.lock, closing(sqlite3.connect(self.path, timeout=2)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            for row, events in rows:
                previous = db.execute('SELECT account,payload,checksum FROM early_hypotheses WHERE id=?', (row[0],)).fetchone()
                if previous is not None:
                    if previous != (row[1],row[3],row[4]): raise ValueError('conflicting immutable early hypothesis')
                else:
                    db.execute('INSERT INTO early_hypotheses VALUES (?,?,?,?,?)', row); inserted += 1
                existing = db.execute('SELECT prediction_id,state,event_at,reason,evidence_sha256 FROM early_events WHERE prediction_id=?', (row[0],)).fetchall()
                # Never rewrite or merge contradictory terminal interpretations of
                # the same prefix; a conflicting historical import is an error.
                for event in events:
                    same_state = [prior for prior in existing if prior[1] == event[1]]
                    if same_state:
                        if same_state[0] != event: raise ValueError('conflicting early lifecycle event')
                    else:
                        if event[1] != 'CREATED' and any(prior[1] != 'CREATED' for prior in existing):
                            raise ValueError('conflicting early terminal event')
                        db.execute('INSERT INTO early_events VALUES (?,?,?,?,?)', event)
            db.execute('DELETE FROM early_hypotheses WHERE recorded_at < ?', (now - MAX_AGE,))
            db.execute('DELETE FROM early_hypotheses WHERE id NOT IN (SELECT id FROM early_hypotheses ORDER BY recorded_at DESC, id DESC LIMIT ?)', (MAX_RECORDS,))
            db.execute('DELETE FROM early_events WHERE prediction_id NOT IN (SELECT id FROM early_hypotheses)')
        return {'inserted':inserted, 'existing':len(rows)-inserted}

    def recent(self, account, limit=30):
        import hashlib
        import json
        if account not in ('DEMO','REAL') or type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError('explicit valid account required')
        now = time.time()
        with self.lock, closing(sqlite3.connect(self.path, timeout=2)) as db:
            rows = db.execute('SELECT id,payload,checksum FROM early_hypotheses WHERE account=? AND recorded_at>=? AND recorded_at<=? ORDER BY recorded_at DESC,id DESC LIMIT ?',
                              (account, now-MAX_AGE, now, limit)).fetchall()
            event_rows = {ident: db.execute('SELECT state,event_at,reason,evidence_sha256 FROM early_events WHERE prediction_id=? ORDER BY CASE state WHEN \'CREATED\' THEN 0 ELSE 1 END', (ident,)).fetchall()
                          for ident, _, _ in rows}
        result = []
        for ident, payload, checksum in rows:
            try:
                if not isinstance(payload, str) or len(payload) > 8192 or hashlib.sha256(payload.encode('ascii')).hexdigest() != checksum:
                    raise ValueError('corrupt early history')
                record = json.loads(payload)
                if self._validated(record, account) != payload or record['prediction_id'] != ident:
                    raise ValueError('corrupt early history')
                events = [dict(zip(('state','event_at','reason','evidence_sha256'), e)) for e in event_rows[ident]]
                record['lifecycle'] = {'classification':'HISTORICAL_UNVERIFIED_REPLAY', 'events':events,
                                       'status':events[-1]['state'] if len(events) > 1 else 'UNRESOLVED'}
                self._events(record)
            except (TypeError, UnicodeError, json.JSONDecodeError) as exc:
                raise ValueError('corrupt early history') from exc
            result.append(record)
        return result
