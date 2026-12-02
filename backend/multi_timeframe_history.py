"""Opt-in private snapshots of unverified, historical multi-timeframe context.

This store does not publish signals, authenticate claims, or store raw CSV.
Snapshots are immutable per account/asset/timeframe-set/close; conflicting
imports roll back the whole transaction. Hashes are not tamper-proof signatures.
"""
from contextlib import closing
import hashlib
import json
import math
import sqlite3
import threading
import time

if __package__:
    from .detection_history import _private_file, MAX_AGE, MAX_RECORDS
    from .multi_timeframe_context import compare_closed_bars
    from .multi_timeframe_lifecycle import disagreement_lifecycles
else:
    from detection_history import _private_file, MAX_AGE, MAX_RECORDS
    from multi_timeframe_context import compare_closed_bars
    from multi_timeframe_lifecycle import disagreement_lifecycles


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False)


def validate_snapshot(snapshot, account):
    if not isinstance(snapshot, dict) or set(snapshot) != {'status','reason','classification','confirmation','decision',
            'probability','evidence','evidence_sha256','limitations'}:
        raise ValueError('invalid multi-timeframe snapshot')
    evidence = snapshot['evidence']
    if not isinstance(evidence, dict) or set(evidence) != {'account_context_claim','asset_claim','market_type_claim','as_of','candles'}:
        raise ValueError('invalid snapshot evidence')
    if evidence['account_context_claim'] != account or evidence['market_type_claim'] != 'NORMAL' or not isinstance(evidence['candles'], list):
        raise ValueError('invalid snapshot scope')
    streams = []
    for candle in evidence['candles']:
        if not isinstance(candle, dict): raise ValueError('invalid snapshot candle')
        state = candle.get('status')
        if state == 'AVAILABLE':
            if set(candle) != {'period_seconds','status','start','end','open','high','low','close','body_direction'}:
                raise ValueError('invalid snapshot candle')
            rows = [{'datetime':candle['start'], **{k:candle[k] for k in ('open','high','low','close')}}]
        elif state == 'UNKNOWN':
            if set(candle) != {'period_seconds','status','reason'} or candle['reason'] != 'LATEST_CLOSED_CANDLE_MISSING':
                raise ValueError('invalid missing candle')
            rows = []
        else:
            raise ValueError('invalid snapshot candle state')
        streams.append({'account_context':account, 'asset':evidence['asset_claim'], 'market_type':'NORMAL',
                        'period_seconds':candle.get('period_seconds'), 'rows':rows})
    expected = compare_closed_bars(streams, account_context=account, asset=evidence['asset_claim'], as_of=evidence['as_of'])
    if snapshot != expected:
        raise ValueError('snapshot evidence mismatch')
    key = {'account':account, 'asset':evidence['asset_claim'], 'market':'NORMAL', 'as_of':evidence['as_of'],
           'periods':[c['period_seconds'] for c in evidence['candles']]}
    return hashlib.sha256(canonical(key).encode('ascii')).hexdigest(), canonical(snapshot)


def validate_episode(episode, account):
    import datetime as dt
    keys = {'id','account_context_claim','asset_claim','market_type_claim','period_seconds','created_start',
            'classification','confirmation','decision','events','status'}
    if (not isinstance(episode, dict) or set(episode) != keys or episode['account_context_claim'] != account or
            episode['market_type_claim'] != 'NORMAL' or episode['classification'] != 'HISTORICAL_UNVERIFIED_MTF_DISAGREEMENT' or
            episode['confirmation'] != 'UNCONFIRMED' or episode['decision'] != 'BLOCK' or
            not isinstance(episode['events'], list) or not 1 <= len(episode['events']) <= 2):
        raise ValueError('invalid disagreement episode')
    events = episode['events']
    period = episode['period_seconds']
    if type(period) is not int or period <= 0: raise ValueError('invalid episode period')
    created = dt.datetime.fromisoformat(episode['created_start']) + dt.timedelta(seconds=period)
    if created.tzinfo is None or created.utcoffset() != dt.timedelta(0): raise ValueError('invalid episode time')
    periods = None
    for index, event in enumerate(events):
        if not isinstance(event, dict) or set(event) != {'state','at','reason','snapshot'}: raise ValueError('invalid disagreement event')
        context = event['snapshot']; validate_snapshot(context, account)
        evidence = context['evidence']
        if evidence['asset_claim'] != episode['asset_claim'] or evidence['as_of'] != event['at']: raise ValueError('invalid episode evidence')
        current_periods = [x['period_seconds'] for x in evidence['candles']]
        if period not in current_periods or (periods is not None and periods != current_periods): raise ValueError('episode timeframe changed')
        periods = current_periods
        at = dt.datetime.fromisoformat(event['at'])
        elapsed = (at - created).total_seconds()
        if index == 0:
            if at != created or event['state'] != 'CREATED' or event['reason'] != 'OPPOSING_CANDLE_BODIES' or context['status'] != 'DISAGREE': raise ValueError('invalid episode creation')
        elif (event['state'] == 'INVALIDATED' and event['reason'] == 'AGREEMENT_OBSERVED' and context['status'] == 'AGREE' and
              0 < elapsed <= 5 * period and elapsed % period == 0):
            pass
        elif (event['state'] == 'EXPIRED' and event['reason'] == 'FIVE_CONTIGUOUS_BARS' and context['status'] == 'DISAGREE' and elapsed == 5 * period):
            pass
        else:
            raise ValueError('invalid disagreement transition')
    if episode['status'] != (events[-1]['state'] if len(events) == 2 else 'UNRESOLVED'): raise ValueError('invalid episode status')
    identity = {'account':account, 'asset':episode['asset_claim'], 'market':'NORMAL', 'period_seconds':period,
                'created_start':episode['created_start'], 'creation_evidence_sha256':events[0]['snapshot']['evidence_sha256']}
    ident = hashlib.sha256(canonical(identity).encode('ascii')).hexdigest()
    if episode['id'] != ident: raise ValueError('invalid episode id')
    return ident


class MultiTimeframeHistory:
    def __init__(self, path):
        self.path = _private_file(path)
        self.lock = threading.Lock()
        with closing(sqlite3.connect(self.path, timeout=2)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            version = db.execute('PRAGMA user_version').fetchone()[0]
            if version == 0:
                if db.execute("SELECT name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall():
                    raise ValueError('unrecognized multi-timeframe history')
                db.execute('CREATE TABLE snapshots (id TEXT PRIMARY KEY NOT NULL, account TEXT NOT NULL, '
                           'recorded_at REAL NOT NULL, payload TEXT NOT NULL, checksum TEXT NOT NULL)')
                db.execute('CREATE TABLE episodes (id TEXT PRIMARY KEY NOT NULL, account TEXT NOT NULL, recorded_at REAL NOT NULL, payload TEXT NOT NULL, checksum TEXT NOT NULL)')
                db.execute('CREATE TABLE episode_events (episode_id TEXT NOT NULL, event_index INTEGER NOT NULL, payload TEXT NOT NULL, checksum TEXT NOT NULL, PRIMARY KEY(episode_id,event_index))')
                db.execute('PRAGMA user_version = 1')
            elif version != 1:
                raise ValueError('unsupported multi-timeframe history version')
            objects = set(db.execute("SELECT type,name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall())
            columns = lambda table: [(r[1],r[2],r[3],r[5]) for r in db.execute('PRAGMA table_info(' + table + ')')]
            expected = [('id','TEXT',1,1), ('account','TEXT',1,0), ('recorded_at','REAL',1,0),
                        ('payload','TEXT',1,0), ('checksum','TEXT',1,0)]
            event_expected = [('episode_id','TEXT',1,1), ('event_index','INTEGER',1,2), ('payload','TEXT',1,0), ('checksum','TEXT',1,0)]
            if objects != {('table','snapshots'),('table','episodes'),('table','episode_events')} or columns('snapshots') != expected or columns('episodes') != expected or columns('episode_events') != event_expected:
                raise ValueError('unexpected multi-timeframe history schema')

    def record_research(self, report, now):
        if (not isinstance(report, dict) or type(now) not in (int,float) or not math.isfinite(now) or now < 0 or
                report.get('signal') != 'BLOCK' or report.get('source_status') != 'UNVERIFIED_IMPORT' or
                report.get('engine_id') != 'REAL_RESEARCH' or report.get('market_type_claim') != 'NORMAL' or
                report.get('account_context') not in ('DEMO','REAL') or not isinstance(report.get('cycles'), list) or
                len(report['cycles']) > 2000):
            raise ValueError('invalid research report')
        account = report['account_context']
        rows = []
        for cycle in report['cycles']:
            context = cycle.get('context_hypotheses', {}).get('multi_timeframe')
            if not isinstance(context, dict) or 'evidence' not in context:
                continue
            if cycle.get('cycle') != 'ANALYZED' or cycle.get('decision') != 'BLOCK':
                raise ValueError('invalid research cycle')
            ident, payload = validate_snapshot(context, account)
            ev = context['evidence']
            if ev['asset_claim'] != report.get('asset_claim') or report.get('timeframe_seconds') not in [c['period_seconds'] for c in ev['candles']]:
                raise ValueError('snapshot report scope mismatch')
            # The observation must be exactly this cycle's close, not future data.
            import datetime as dt
            from_time = dt.datetime.fromisoformat(cycle['timestamp']) + dt.timedelta(seconds=report['timeframe_seconds'])
            if from_time.isoformat() != ev['as_of']:
                raise ValueError('snapshot cycle mismatch')
            checksum = hashlib.sha256(payload.encode('ascii')).hexdigest()
            rows.append((ident, account, float(now), payload, checksum))
        episodes = disagreement_lifecycles(report['cycles'], account=account, asset=report.get('asset_claim'), period=report.get('timeframe_seconds'))
        if report.get('multi_timeframe_disagreements', []) != episodes: raise ValueError('disagreement lifecycle mismatch')
        episode_rows = []
        for episode in episodes:
            ident = validate_episode(episode, account)
            base = canonical({k:v for k,v in episode.items() if k not in ('events','status')})
            episode_rows.append((ident, base, episode['events']))
        inserted, episode_inserted, event_inserted = 0, 0, 0
        with self.lock, closing(sqlite3.connect(self.path, timeout=2)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            for row in rows:
                previous = db.execute('SELECT account,payload,checksum FROM snapshots WHERE id=?', (row[0],)).fetchone()
                if previous is not None:
                    if previous != (row[1], row[3], row[4]): raise ValueError('conflicting immutable snapshot')
                else:
                    db.execute('INSERT INTO snapshots VALUES (?,?,?,?,?)', row); inserted += 1
            for ident, base, events in episode_rows:
                check = hashlib.sha256(base.encode('ascii')).hexdigest()
                previous = db.execute('SELECT account,payload,checksum FROM episodes WHERE id=?', (ident,)).fetchone()
                if previous is not None:
                    if previous != (account,base,check): raise ValueError('conflicting disagreement episode')
                else:
                    db.execute('INSERT INTO episodes VALUES (?,?,?,?,?)', (ident,account,float(now),base,check)); episode_inserted += 1
                old = db.execute('SELECT event_index,payload,checksum FROM episode_events WHERE episode_id=? ORDER BY event_index', (ident,)).fetchall()
                for index, event in enumerate(events):
                    text = canonical(event); check = hashlib.sha256(text.encode('ascii')).hexdigest()
                    if index < len(old):
                        if old[index] != (index,text,check): raise ValueError('conflicting immutable disagreement event')
                    else:
                        db.execute('INSERT INTO episode_events VALUES (?,?,?,?)', (ident,index,text,check)); event_inserted += 1
            db.execute('DELETE FROM snapshots WHERE recorded_at < ?', (now - MAX_AGE,))
            db.execute('DELETE FROM snapshots WHERE id NOT IN (SELECT id FROM snapshots ORDER BY recorded_at DESC,id DESC LIMIT ?)', (MAX_RECORDS,))
            db.execute('DELETE FROM episodes WHERE recorded_at < ?', (now - MAX_AGE,))
            db.execute('DELETE FROM episodes WHERE id NOT IN (SELECT id FROM episodes ORDER BY recorded_at DESC,id DESC LIMIT ?)', (MAX_RECORDS,))
            db.execute('DELETE FROM episode_events WHERE episode_id NOT IN (SELECT id FROM episodes)')
        return {'inserted':inserted, 'existing':len(rows)-inserted, 'episodes_inserted':episode_inserted, 'events_added':event_inserted}

    def recent(self, account, limit=30):
        if account not in ('DEMO','REAL') or type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError('explicit account required')
        now = time.time()
        with self.lock, closing(sqlite3.connect(self.path, timeout=2)) as db:
            rows = db.execute('SELECT id,payload,checksum FROM snapshots WHERE account=? AND recorded_at>=? AND recorded_at<=? '
                              'ORDER BY recorded_at DESC,id DESC LIMIT ?', (account, now-MAX_AGE, now, limit)).fetchall()
        result = []
        for ident, payload, checksum in rows:
            if not isinstance(payload, str) or len(payload) > 16384 or hashlib.sha256(payload.encode('ascii')).hexdigest() != checksum:
                raise ValueError('corrupt snapshot')
            snapshot = json.loads(payload)
            checked_id, checked_payload = validate_snapshot(snapshot, account)
            if ident != checked_id or checked_payload != payload: raise ValueError('corrupt snapshot')
            result.append(snapshot)
        return result

    def recent_episodes(self, account, limit=30):
        if account not in ('DEMO','REAL') or type(limit) is not int or not 1 <= limit <= 100: raise ValueError('explicit account required')
        now = time.time()
        with self.lock, closing(sqlite3.connect(self.path, timeout=2)) as db:
            rows = db.execute('SELECT id,payload,checksum FROM episodes WHERE account=? AND recorded_at>=? AND recorded_at<=? ORDER BY recorded_at DESC,id DESC LIMIT ?', (account,now-MAX_AGE,now,limit)).fetchall()
            event_rows = {ident:db.execute('SELECT event_index,payload,checksum FROM episode_events WHERE episode_id=? ORDER BY event_index', (ident,)).fetchall() for ident,_,_ in rows}
        result = []
        for ident, payload, checksum in rows:
            if not isinstance(payload, str) or len(payload) > 4096 or hashlib.sha256(payload.encode('ascii')).hexdigest() != checksum: raise ValueError('corrupt disagreement episode')
            episode = json.loads(payload)
            if canonical(episode) != payload or episode.get('id') != ident: raise ValueError('corrupt disagreement episode')
            events = []
            for index, text, check in event_rows[ident]:
                if index != len(events) or not isinstance(text, str) or len(text) > 32768 or hashlib.sha256(text.encode('ascii')).hexdigest() != check: raise ValueError('corrupt disagreement event')
                event = json.loads(text)
                if canonical(event) != text: raise ValueError('noncanonical event')
                events.append(event)
            episode['events'] = events
            episode['status'] = events[-1]['state'] if len(events) > 1 else 'UNRESOLVED'
            validate_episode(episode, account)
            result.append(episode)
        return result
