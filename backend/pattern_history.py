"""Opt-in private immutable imported shape lifecycle history; never live signals."""
from contextlib import closing
import hashlib
import json
import math
import sqlite3
import threading
import time

if __package__:
    from .detection_history import _private_file, MAX_AGE, MAX_RECORDS
    from .pattern_research_lifecycle import pattern_lifecycles, _hash
else:
    from detection_history import _private_file, MAX_AGE, MAX_RECORDS
    from pattern_research_lifecycle import pattern_lifecycles, _hash


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False)


def _checksum(value):
    return hashlib.sha256(value.encode('ascii')).hexdigest()


def _validate_base(base, account):
    keys = {'id','account_context_claim','asset_claim','market_type_claim','period_seconds','family','name','created_start',
            'evidence','classification','confirmation','decision'}
    if (not isinstance(base, dict) or set(base) != keys or base['account_context_claim'] != account or
            base['market_type_claim'] != 'NORMAL' or base['classification'] != 'HISTORICAL_UNVERIFIED_SHAPE_LIFECYCLE' or
            base['confirmation'] != 'UNCONFIRMED' or base['decision'] != 'BLOCK' or base['family'] not in ('CANDLE','CHART') or
            not isinstance(base['name'], str) or not 1 <= len(base['name']) <= 100 or not isinstance(base['evidence'], dict)):
        raise ValueError('invalid pattern snapshot')
    try:
        if __package__:
            from .candle_intelligence import PERSONAL_FOREX_CANDIDATES, PERSONAL_PERIODS, parse_row
        else:
            from candle_intelligence import PERSONAL_FOREX_CANDIDATES, PERSONAL_PERIODS, parse_row
        if account not in ('DEMO','REAL') or base['asset_claim'] not in PERSONAL_FOREX_CANDIDATES or type(base['period_seconds']) is not int or base['period_seconds'] not in PERSONAL_PERIODS:
            raise ValueError('invalid pattern scope')
        ev = base['evidence']; candle = ev['candle']; pattern = ev['pattern']; digest = ev['input_prefix_sha256']
        if set(ev) != {'candle','pattern','input_prefix_sha256'} or set(candle) != {'timestamp','open','high','low','close'} or not isinstance(pattern, dict) or pattern.get('name') != base['name'] or pattern.get('confirmation') != 'UNCONFIRMED' or pattern.get('directional_signal') is not False:
            raise ValueError('invalid shape evidence')
        if not isinstance(digest, str) or len(digest) != 64 or any(c not in '0123456789abcdef' for c in digest): raise ValueError('invalid evidence hash')
        parsed = parse_row({'datetime':candle['timestamp'], **{k:candle[k] for k in ('open','high','low','close')}}, base['period_seconds'])
        if candle['timestamp'] != base['created_start'] or parsed['t'].isoformat() != base['created_start']: raise ValueError('invalid creation time')
        identity = {'account':account, 'asset':base['asset_claim'], 'market':'NORMAL', 'period_seconds':base['period_seconds'],
                    'family':base['family'], 'name':base['name'], 'created_start':base['created_start'], 'evidence':ev}
        if _hash(identity) != base['id']: raise ValueError('invalid pattern id')
    except (KeyError, TypeError, OverflowError) as exc:
        raise ValueError('invalid pattern evidence') from exc
    return _json(base)


def _validate_events(base, events):
    import datetime as dt
    if not isinstance(events, list) or not 1 <= len(events) <= 6: raise ValueError('invalid pattern events')
    created = dt.datetime.fromisoformat(base['created_start']) + dt.timedelta(seconds=base['period_seconds'])
    previous = created - dt.timedelta(seconds=base['period_seconds'])
    terminal = False
    for i, event in enumerate(events):
        if not isinstance(event, dict) or set(event) != {'state','at','reason','evidence_sha256'}: raise ValueError('invalid pattern event')
        digest = event['evidence_sha256']
        if not isinstance(digest, str) or len(digest) != 64 or any(c not in '0123456789abcdef' for c in digest): raise ValueError('invalid event evidence')
        at = dt.datetime.fromisoformat(event['at'])
        if at.tzinfo is None or at.utcoffset() != dt.timedelta(0) or at <= previous or terminal: raise ValueError('invalid event order')
        delta = (at - created).total_seconds()
        if delta < 0 or delta % base['period_seconds'] or delta > 5 * base['period_seconds']: raise ValueError('invalid event time')
        if i == 0:
            if event != {'state':'CREATED','at':created.isoformat(),'reason':'HISTORICAL_SHAPE','evidence_sha256':base['evidence']['input_prefix_sha256']}:
                raise ValueError('invalid creation event')
        elif event['state'] == 'RETEST' and event['reason'] == 'RANGE_INTERSECTION' and delta < 5 * base['period_seconds']:
            pass
        elif event['state'] == 'INVALIDATED' and event['reason'] == 'CLOSE_OUTSIDE_CREATION_RANGE':
            terminal = True
        elif event['state'] == 'EXPIRED' and event['reason'] == 'FIVE_CONTIGUOUS_BARS' and delta == 5 * base['period_seconds']:
            terminal = True
        else:
            raise ValueError('invalid pattern transition')
        previous = at


class PatternHistory:
    def __init__(self, path):
        self.path = _private_file(path); self.lock = threading.Lock()
        with closing(sqlite3.connect(self.path, timeout=2)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            version = db.execute('PRAGMA user_version').fetchone()[0]
            if version == 0:
                if db.execute("SELECT name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall(): raise ValueError('unrecognized pattern database')
                db.execute('CREATE TABLE patterns (id TEXT PRIMARY KEY NOT NULL, account TEXT NOT NULL, recorded_at REAL NOT NULL, payload TEXT NOT NULL, checksum TEXT NOT NULL)')
                db.execute('CREATE TABLE pattern_events (pattern_id TEXT NOT NULL, event_index INTEGER NOT NULL, payload TEXT NOT NULL, checksum TEXT NOT NULL, PRIMARY KEY(pattern_id,event_index))')
                db.execute('PRAGMA user_version = 1')
            elif version != 1: raise ValueError('unsupported pattern database version')
            objects = set(db.execute("SELECT type,name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall())
            expected = {('table','patterns'),('table','pattern_events')}
            cols = lambda table: [(r[1],r[2],r[3],r[5]) for r in db.execute('PRAGMA table_info(' + table + ')')]
            if objects != expected or cols('patterns') != [('id','TEXT',1,1),('account','TEXT',1,0),('recorded_at','REAL',1,0),('payload','TEXT',1,0),('checksum','TEXT',1,0)] or cols('pattern_events') != [('pattern_id','TEXT',1,1),('event_index','INTEGER',1,2),('payload','TEXT',1,0),('checksum','TEXT',1,0)]:
                raise ValueError('unexpected pattern database schema')

    def record_research(self, report, now):
        if (not isinstance(report, dict) or type(now) not in (int,float) or not math.isfinite(now) or now < 0 or
                report.get('source_status') != 'UNVERIFIED_IMPORT' or report.get('signal') != 'BLOCK' or
                report.get('market_type_claim') != 'NORMAL' or report.get('engine_id') != 'REAL_RESEARCH' or
                report.get('account_context') not in ('DEMO','REAL') or not isinstance(report.get('cycles'), list) or len(report['cycles']) > 2000):
            raise ValueError('invalid pattern report')
        account = report['account_context']
        expected = pattern_lifecycles(report['cycles'], account=account, asset=report['asset_claim'], period=report['timeframe_seconds'])
        if report.get('pattern_lifecycles') != expected: raise ValueError('pattern lifecycle mismatch')
        rows = []
        for record in expected:
            base = {k:v for k,v in record.items() if k not in ('events','status')}
            payload = _validate_base(base, account); _validate_events(base, record['events'])
            rows.append((base['id'], payload, record['events']))
        inserted, events_added = 0, 0
        with self.lock, closing(sqlite3.connect(self.path, timeout=2)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            for ident, payload, events in rows:
                previous = db.execute('SELECT account,payload,checksum FROM patterns WHERE id=?', (ident,)).fetchone()
                if previous is not None:
                    if previous != (account,payload,_checksum(payload)): raise ValueError('conflicting pattern snapshot')
                else:
                    db.execute('INSERT INTO patterns VALUES (?,?,?,?,?)', (ident,account,float(now),payload,_checksum(payload))); inserted += 1
                old = db.execute('SELECT event_index,payload,checksum FROM pattern_events WHERE pattern_id=? ORDER BY event_index', (ident,)).fetchall()
                for index, event in enumerate(events):
                    text = _json(event)
                    if index < len(old):
                        if old[index] != (index,text,_checksum(text)): raise ValueError('conflicting immutable pattern event')
                    else:
                        db.execute('INSERT INTO pattern_events VALUES (?,?,?,?)', (ident,index,text,_checksum(text))); events_added += 1
            db.execute('DELETE FROM patterns WHERE recorded_at < ?', (now-MAX_AGE,))
            db.execute('DELETE FROM patterns WHERE id NOT IN (SELECT id FROM patterns ORDER BY recorded_at DESC,id DESC LIMIT ?)', (MAX_RECORDS,))
            db.execute('DELETE FROM pattern_events WHERE pattern_id NOT IN (SELECT id FROM patterns)')
        return {'inserted':inserted, 'existing':len(rows)-inserted, 'events_added':events_added}

    def recent(self, account, limit=30):
        if account not in ('DEMO','REAL') or type(limit) is not int or not 1 <= limit <= 100: raise ValueError('explicit account required')
        now = time.time()
        with self.lock, closing(sqlite3.connect(self.path, timeout=2)) as db:
            rows = db.execute('SELECT id,payload,checksum FROM patterns WHERE account=? AND recorded_at>=? AND recorded_at<=? ORDER BY recorded_at DESC,id DESC LIMIT ?', (account,now-MAX_AGE,now,limit)).fetchall()
            event_rows = {ident:db.execute('SELECT event_index,payload,checksum FROM pattern_events WHERE pattern_id=? ORDER BY event_index', (ident,)).fetchall() for ident,_,_ in rows}
        result = []
        for ident, payload, checksum in rows:
            if not isinstance(payload, str) or len(payload) > 16384 or _checksum(payload) != checksum: raise ValueError('corrupt pattern')
            base = json.loads(payload)
            if _validate_base(base,account) != payload or base['id'] != ident: raise ValueError('corrupt pattern')
            events = []
            for index, text, check in event_rows[ident]:
                if index != len(events) or not isinstance(text, str) or len(text) > 2048 or _checksum(text) != check: raise ValueError('corrupt event')
                event = json.loads(text)
                if _json(event) != text: raise ValueError('noncanonical event')
                events.append(event)
            _validate_events(base, events)
            base['events'] = events
            base['status'] = events[-1]['state'] if events[-1]['state'] in ('INVALIDATED','EXPIRED') else 'UNRESOLVED'
            result.append(base)
        return result
