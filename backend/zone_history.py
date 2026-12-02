"""Opt-in private historical pivot-zone/proxy records; never trading signals."""
from contextlib import closing
import datetime as dt
from decimal import Decimal
import hashlib
import json
import math
import sqlite3
import threading
import time

if __package__:
    from .candle_intelligence import PERSONAL_FOREX_CANDIDATES, PERSONAL_PERIODS, parse_row, price
    from .detection_history import _private_file, MAX_AGE, MAX_RECORDS
    from .zone_research_lifecycle import zone_lifecycles, _hash
else:
    from candle_intelligence import PERSONAL_FOREX_CANDIDATES, PERSONAL_PERIODS, parse_row, price
    from detection_history import _private_file, MAX_AGE, MAX_RECORDS
    from zone_research_lifecycle import zone_lifecycles, _hash


def _json(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False)


def _checksum(value):
    return hashlib.sha256(value.encode('ascii')).hexdigest()


def validate_base(base, account):
    keys = {'id','account_context_claim','asset_claim','market_type_claim','period_seconds','kind','lower','upper',
            'pivot_count','created_start','evidence','classification','confirmation','decision'}
    if (not isinstance(base, dict) or set(base) != keys or account not in ('DEMO','REAL') or base['account_context_claim'] != account or
            base['market_type_claim'] != 'NORMAL' or base['asset_claim'] not in PERSONAL_FOREX_CANDIDATES or
            type(base['period_seconds']) is not int or base['period_seconds'] not in PERSONAL_PERIODS or
            base['kind'] not in ('SUPPORT','RESISTANCE','DEMAND_PROXY','SUPPLY_PROXY') or
            type(base['pivot_count']) is not int or not 1 <= base['pivot_count'] <= 24 or
            base['classification'] != 'HISTORICAL_UNVERIFIED_PIVOT_ZONE' or base['confirmation'] != 'UNCONFIRMED' or base['decision'] != 'BLOCK'):
        raise ValueError('invalid zone scope')
    try:
        lower, upper = price(base['lower']), price(base['upper'])
        if lower > upper: raise ValueError('invalid zone bounds')
        ev = base['evidence']; zone = ev['zone']; candle = ev['candle']; digest = ev['input_prefix_sha256']
        if set(ev) != {'zone','candle','input_prefix_sha256'} or set(candle) != {'timestamp','open','high','low','close'} or not isinstance(zone, dict): raise ValueError('invalid zone evidence')
        source_kind = 'SUPPORT' if base['kind'] in ('SUPPORT','DEMAND_PROXY') else 'RESISTANCE'
        if (zone.get('kind') != source_kind or str(price(zone.get('lower'))) != base['lower'] or str(price(zone.get('upper'))) != base['upper'] or
                zone.get('pivot_count') != base['pivot_count'] or zone.get('status') != 'UNVERIFIED_HEURISTIC' or zone.get('confirmation') != 'UNVERIFIED'):
            raise ValueError('invalid zone provenance')
        if not isinstance(digest,str) or len(digest) != 64 or any(c not in '0123456789abcdef' for c in digest): raise ValueError('invalid evidence hash')
        parsed = parse_row({'datetime':candle['timestamp'], **{k:candle[k] for k in ('open','high','low','close')}}, base['period_seconds'])
        if candle['timestamp'] != base['created_start'] or parsed['t'].isoformat() != base['created_start']: raise ValueError('invalid creation time')
        identity = {'account':account,'asset':base['asset_claim'],'market':'NORMAL','period_seconds':base['period_seconds'],'kind':base['kind'],
                    'lower':base['lower'],'upper':base['upper'],'created_start':base['created_start'],'evidence':ev}
        if base['id'] != _hash(identity): raise ValueError('invalid zone identity')
    except (KeyError, TypeError, OverflowError) as exc:
        raise ValueError('invalid zone evidence') from exc
    return _json(base)


def validate_events(base, events):
    if not isinstance(events,list) or not 1 <= len(events) <= 42: raise ValueError('invalid zone events')
    created = dt.datetime.fromisoformat(base['created_start']) + dt.timedelta(seconds=base['period_seconds'])
    previous_at, previous_state, terminal = None, None, False
    lower, upper = Decimal(base['lower']), Decimal(base['upper'])
    support = base['kind'] in ('SUPPORT','DEMAND_PROXY')
    for index, event in enumerate(events):
        if not isinstance(event,dict) or set(event) != {'state','at','reason','evidence_sha256','candle'}: raise ValueError('invalid zone event')
        digest = event['evidence_sha256']; candle = event['candle']
        if not isinstance(digest,str) or len(digest) != 64 or any(c not in '0123456789abcdef' for c in digest) or not isinstance(candle,dict) or set(candle) != {'timestamp','open','high','low','close'}: raise ValueError('invalid zone event evidence')
        parsed = parse_row({'datetime':candle['timestamp'], **{k:candle[k] for k in ('open','high','low','close')}}, base['period_seconds'])
        at = dt.datetime.fromisoformat(event['at'])
        if at != parsed['t'] + dt.timedelta(seconds=base['period_seconds']) or at.utcoffset() != dt.timedelta(0): raise ValueError('invalid event time')
        delta = (at-created).total_seconds()
        if delta < 0 or delta > 20*base['period_seconds'] or delta % base['period_seconds'] or terminal: raise ValueError('invalid zone transition time')
        if previous_at is not None and (at < previous_at or (at == previous_at and (previous_state,event['state']) not in (('RETEST','REJECTION'),('BREAKOUT','INVALIDATED')))): raise ValueError('invalid event order')
        state, reason = event['state'], event['reason']
        close, high, low = parsed['c'], parsed['h'], parsed['l']
        broken = close < lower if support else close > upper
        if index == 0:
            if state != 'CREATED' or reason != 'PRIOR_PIVOT_CLUSTER' or at != created or candle != base['evidence']['candle'] or digest != base['evidence']['input_prefix_sha256']: raise ValueError('invalid zone creation')
        elif state == 'RETEST' and reason == 'NEW_RANGE_INTERSECTION' and low <= upper and high >= lower and not broken and delta < 20*base['period_seconds']:
            pass
        elif state == 'REJECTION' and reason == 'CLOSE_AWAY_FROM_ZONE' and previous_state == 'RETEST' and at == previous_at and ((support and close > upper) or (not support and close < lower)):
            pass
        elif state == 'BREAKOUT' and reason == 'CLOSE_THROUGH_ADVERSE_BOUNDARY' and broken:
            pass
        elif state == 'INVALIDATED' and reason == 'CLOSE_THROUGH_ADVERSE_BOUNDARY' and broken and previous_state == 'BREAKOUT' and at == previous_at:
            terminal = True
        elif state == 'EXPIRED' and reason == 'TWENTY_CONTIGUOUS_BARS' and delta == 20*base['period_seconds'] and not broken:
            terminal = True
        else:
            raise ValueError('invalid zone event')
        previous_at, previous_state = at, state
    if previous_state == 'BREAKOUT': raise ValueError('breakout missing invalidation')


class ZoneHistory:
    def __init__(self,path):
        self.path = _private_file(path); self.lock = threading.Lock()
        with closing(sqlite3.connect(self.path,timeout=2)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            version = db.execute('PRAGMA user_version').fetchone()[0]
            if version == 0:
                if db.execute("SELECT name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall(): raise ValueError('unrecognized zone database')
                db.execute('CREATE TABLE zones (id TEXT PRIMARY KEY NOT NULL, account TEXT NOT NULL, recorded_at REAL NOT NULL, payload TEXT NOT NULL, checksum TEXT NOT NULL)')
                db.execute('CREATE TABLE zone_events (zone_id TEXT NOT NULL, event_index INTEGER NOT NULL, payload TEXT NOT NULL, checksum TEXT NOT NULL, PRIMARY KEY(zone_id,event_index))')
                db.execute('PRAGMA user_version = 1')
            elif version != 1: raise ValueError('unsupported zone database version')
            objects = set(db.execute("SELECT type,name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall())
            cols = lambda table: [(r[1],r[2],r[3],r[5]) for r in db.execute('PRAGMA table_info(' + table + ')')]
            if objects != {('table','zones'),('table','zone_events')} or cols('zones') != [('id','TEXT',1,1),('account','TEXT',1,0),('recorded_at','REAL',1,0),('payload','TEXT',1,0),('checksum','TEXT',1,0)] or cols('zone_events') != [('zone_id','TEXT',1,1),('event_index','INTEGER',1,2),('payload','TEXT',1,0),('checksum','TEXT',1,0)]: raise ValueError('unexpected zone database schema')

    def record_research(self,report,now):
        if (not isinstance(report,dict) or type(now) not in (int,float) or not math.isfinite(now) or now < 0 or
                report.get('source_status') != 'UNVERIFIED_IMPORT' or report.get('signal') != 'BLOCK' or
                report.get('market_type_claim') != 'NORMAL' or report.get('engine_id') != 'REAL_RESEARCH' or
                report.get('account_context') not in ('DEMO','REAL') or not isinstance(report.get('cycles'),list) or len(report['cycles']) > 2000): raise ValueError('invalid zone report')
        account = report['account_context']
        expected = zone_lifecycles(report['cycles'], account=account, asset=report['asset_claim'], period=report['timeframe_seconds'])
        if report.get('zone_lifecycles') != expected: raise ValueError('zone lifecycle mismatch')
        # An extended conflicting replay may omit a formerly stored event
        # entirely. Compare its covered contiguous interval too; a genuinely
        # shorter import or a gap cannot contradict evidence it does not cover.
        segment_end = {}
        segment = []
        def finish_segment():
            if segment:
                end = dt.datetime.fromisoformat(segment[-1]) + dt.timedelta(seconds=report['timeframe_seconds'])
                for stamp in segment: segment_end[stamp] = end
        for cycle in report['cycles']:
            if cycle.get('cycle') != 'ANALYZED':
                finish_segment(); segment = []; continue
            stamp = cycle['timestamp']
            if segment and (dt.datetime.fromisoformat(stamp) - dt.datetime.fromisoformat(segment[-1])).total_seconds() != report['timeframe_seconds']:
                finish_segment(); segment = []
            segment.append(stamp)
        finish_segment()
        rows = []
        for record in expected:
            base = {k:v for k,v in record.items() if k not in ('events','status','strength')}
            payload = validate_base(base,account); validate_events(base,record['events'])
            rows.append((base['id'],payload,record['events']))
        inserted, events_added = 0, 0
        with self.lock, closing(sqlite3.connect(self.path,timeout=2)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            for ident,payload,events in rows:
                previous = db.execute('SELECT account,payload,checksum FROM zones WHERE id=?',(ident,)).fetchone()
                if previous is not None:
                    if previous != (account,payload,_checksum(payload)): raise ValueError('conflicting zone snapshot')
                else:
                    db.execute('INSERT INTO zones VALUES (?,?,?,?,?)',(ident,account,float(now),payload,_checksum(payload))); inserted += 1
                old = db.execute('SELECT event_index,payload,checksum FROM zone_events WHERE zone_id=? ORDER BY event_index',(ident,)).fetchall()
                for index, text, check in old[len(events):]:
                    if not isinstance(text, str) or _checksum(text) != check: raise ValueError('corrupt stored zone event')
                    prior_event = json.loads(text)
                    if dt.datetime.fromisoformat(prior_event['at']) <= segment_end[json.loads(payload)['created_start']]:
                        raise ValueError('conflicting immutable zone event omitted by covered replay')
                for index,event in enumerate(events):
                    text = _json(event)
                    if index < len(old):
                        if old[index] != (index,text,_checksum(text)): raise ValueError('conflicting immutable zone event')
                    else:
                        db.execute('INSERT INTO zone_events VALUES (?,?,?,?)',(ident,index,text,_checksum(text))); events_added += 1
            db.execute('DELETE FROM zones WHERE recorded_at < ?', (now-MAX_AGE,))
            db.execute('DELETE FROM zones WHERE id NOT IN (SELECT id FROM zones ORDER BY recorded_at DESC,id DESC LIMIT ?)',(MAX_RECORDS,))
            db.execute('DELETE FROM zone_events WHERE zone_id NOT IN (SELECT id FROM zones)')
        return {'inserted':inserted,'existing':len(rows)-inserted,'events_added':events_added}

    def recent(self,account,limit=30):
        if account not in ('DEMO','REAL') or type(limit) is not int or not 1 <= limit <= 100: raise ValueError('explicit account required')
        now = time.time()
        with self.lock, closing(sqlite3.connect(self.path,timeout=2)) as db:
            rows = db.execute('SELECT id,payload,checksum FROM zones WHERE account=? AND recorded_at>=? AND recorded_at<=? ORDER BY recorded_at DESC,id DESC LIMIT ?', (account,now-MAX_AGE,now,limit)).fetchall()
            event_rows = {ident:db.execute('SELECT event_index,payload,checksum FROM zone_events WHERE zone_id=? ORDER BY event_index',(ident,)).fetchall() for ident,_,_ in rows}
        result = []
        for ident,payload,checksum in rows:
            if not isinstance(payload,str) or len(payload)>16384 or _checksum(payload)!=checksum: raise ValueError('corrupt zone')
            base = json.loads(payload)
            if validate_base(base,account) != payload or base['id'] != ident: raise ValueError('corrupt zone')
            events = []
            for index,text,check in event_rows[ident]:
                if index != len(events) or not isinstance(text,str) or len(text)>4096 or _checksum(text)!=check: raise ValueError('corrupt zone event')
                event = json.loads(text)
                if _json(event) != text: raise ValueError('noncanonical zone event')
                events.append(event)
            validate_events(base,events)
            base['events'] = events
            base['status'] = events[-1]['state'] if events[-1]['state'] in ('INVALIDATED','EXPIRED') else 'UNRESOLVED'
            base['strength'] = min(100,base['pivot_count'] + sum(e['state']=='REJECTION' for e in events))
            result.append(base)
        return result
