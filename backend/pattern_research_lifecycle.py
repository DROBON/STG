"""Causal historical shape lifecycle, descriptive only and never a signal.

A generic range rule is applied to *all* existing shape names. It does not
claim that a chart pattern has been confirmed or that this heuristic matches
any standard pattern definition. Gaps terminate observation as unresolved.
"""
import datetime as dt
import hashlib
import json
from decimal import Decimal


def _hash(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('ascii')).hexdigest()


def pattern_lifecycles(cycles, *, account, asset, period):
    records, active = [], {}
    prefix = hashlib.sha256()
    previous_time = None
    for cycle in cycles:
        if cycle.get('cycle') != 'ANALYZED':
            active.clear(); prefix = hashlib.sha256(); previous_time = None
            continue
        t = dt.datetime.fromisoformat(cycle['timestamp'])
        if previous_time is not None and (t - previous_time).total_seconds() != period:
            active.clear(); prefix = hashlib.sha256()
        previous_time = t
        m = cycle['microstructure']
        candle = {'timestamp':cycle['timestamp'], **{k:m[k] for k in ('open','high','low','close')}}
        prefix.update((json.dumps(candle, sort_keys=True, separators=(',', ':'), ensure_ascii=True) + '\n').encode('ascii'))
        digest = prefix.hexdigest()
        at = (t + dt.timedelta(seconds=period)).isoformat()
        for name, record in list(active.items()):
            elapsed = int((t - dt.datetime.fromisoformat(record['created_start'])).total_seconds() // period)
            low, high = Decimal(record['evidence']['candle']['low']), Decimal(record['evidence']['candle']['high'])
            close, bar_low, bar_high = Decimal(m['close']), Decimal(m['low']), Decimal(m['high'])
            if close < low or close > high:
                state, reason = 'INVALIDATED', 'CLOSE_OUTSIDE_CREATION_RANGE'
            elif elapsed >= 5:
                state, reason = 'EXPIRED', 'FIVE_CONTIGUOUS_BARS'
            elif bar_low <= high and bar_high >= low:
                state, reason = 'RETEST', 'RANGE_INTERSECTION'
            else:
                continue
            record['events'].append({'state':state, 'at':at, 'reason':reason, 'evidence_sha256':digest})
            if state in ('INVALIDATED','EXPIRED'):
                record['status'] = state
                del active[name]
        shapes = [('CANDLE', item) for item in cycle.get('patterns', [])] + [('CHART', item) for item in cycle.get('chart_pattern_shapes', [])]
        for family, shape in shapes:
            name = shape.get('name')
            key = (family, name)
            if not isinstance(name, str) or key in active: continue
            evidence = {'candle':candle, 'pattern':shape, 'input_prefix_sha256':digest}
            identity = {'account':account, 'asset':asset, 'market':'NORMAL', 'period_seconds':period,
                        'family':family, 'name':name, 'created_start':cycle['timestamp'], 'evidence':evidence}
            ident = _hash(identity)
            record = {'id':ident, 'account_context_claim':account, 'asset_claim':asset, 'market_type_claim':'NORMAL',
                      'period_seconds':period, 'family':family, 'name':name, 'created_start':cycle['timestamp'],
                      'evidence':evidence, 'events':[{'state':'CREATED','at':at,'reason':'HISTORICAL_SHAPE',
                                                       'evidence_sha256':digest}], 'status':'UNRESOLVED',
                      'classification':'HISTORICAL_UNVERIFIED_SHAPE_LIFECYCLE', 'confirmation':'UNCONFIRMED', 'decision':'BLOCK'}
            records.append(record); active[key] = record
            if len(records) > 4000:
                raise ValueError('too many shape lifecycle records; narrow import')
    return records
