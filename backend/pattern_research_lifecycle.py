"""Causal historical shape lifecycle, descriptive only and never a signal.

A generic range rule is applied to *all* existing shape names. It does not
claim that a chart pattern has been confirmed or that this heuristic matches
any standard pattern definition. Gaps terminate observation as unresolved.
"""
import datetime as dt
import hashlib
import json
from decimal import Decimal
from collections import deque


def _hash(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('ascii')).hexdigest()


# Experimental, pattern-specific directional follow-through. This is separate
# from the established generic range lifecycle/history format: replay never
# rewrites or migrates the latter's immutable records.
_DIRECTIONAL = {
    'BULLISH_ENGULFING':'UP', 'BEARISH_ENGULFING':'DOWN',
    'BULLISH_HARAMI_SHAPE':'UP', 'BEARISH_HARAMI_SHAPE':'DOWN',
    'PIERCING_LINE':'UP', 'DARK_CLOUD_COVER':'DOWN',
    'BULLISH_KICKER_SHAPE':'UP', 'BEARISH_KICKER_SHAPE':'DOWN',
    'MORNING_STAR_SHAPE':'UP', 'EVENING_STAR_SHAPE':'DOWN',
    'MORNING_DOJI_STAR_SHAPE':'UP', 'EVENING_DOJI_STAR_SHAPE':'DOWN',
    'THREE_INSIDE_UP_SHAPE':'UP', 'THREE_INSIDE_DOWN_SHAPE':'DOWN',
    'THREE_OUTSIDE_UP_SHAPE':'UP', 'THREE_OUTSIDE_DOWN_SHAPE':'DOWN',
    'THREE_WHITE_SOLDIERS_SHAPE':'UP', 'THREE_BLACK_CROWS_SHAPE':'DOWN',
    'RISING_THREE_METHODS_SHAPE':'UP', 'FALLING_THREE_METHODS_SHAPE':'DOWN',
}


# Each detector in candle_intelligence uses exactly this many consecutive bars.
_FORMATION_LENGTH = {name: (5 if 'THREE_METHODS' in name else 3 if name.startswith(
    ('MORNING_', 'EVENING_', 'THREE_INSIDE_', 'THREE_OUTSIDE_',
     'THREE_WHITE_', 'THREE_BLACK_')) else 2) for name in _DIRECTIONAL}


def directional_hypotheses(cycles, *, account, asset, period, allow_unknown_research=False):
    """Causal response-only research on directional imported shapes.

    Close beyond the formation range in the expected direction is a hypothesis,
    not verified confirmation. An adverse close invalidates; a later touch and
    close on the favorable side is a retest hypothesis. Five contiguous bars
    expire it; gaps leave it unresolved. Never used for signals or persistence.
    """
    if (type(allow_unknown_research) is not bool or account not in (('DEMO', 'REAL', 'UNKNOWN') if allow_unknown_research else ('DEMO', 'REAL')) or
            type(period) is not int or period <= 0):
        raise ValueError('invalid directional research scope')
    records, active = [], {}
    prefix = hashlib.sha256(); previous = None
    window = deque(maxlen=5)
    for cycle in cycles:
        if cycle.get('cycle') != 'ANALYZED':
            active.clear(); prefix = hashlib.sha256(); previous = None; window.clear()
            continue
        t = dt.datetime.fromisoformat(cycle['timestamp'])
        if previous is not None and (t - previous).total_seconds() != period:
            active.clear(); prefix = hashlib.sha256(); window.clear()
        previous = t
        m = cycle['microstructure']
        candle = {'timestamp':cycle['timestamp'], **{k:m[k] for k in ('open','high','low','close')}}
        prefix.update((json.dumps(candle, sort_keys=True, separators=(',', ':'), ensure_ascii=True) + '\n').encode('ascii'))
        digest = prefix.hexdigest()
        window.append((cycle['row'], candle))
        at = (t + dt.timedelta(seconds=period)).isoformat()
        close, bar_low, bar_high = Decimal(m['close']), Decimal(m['low']), Decimal(m['high'])
        def emit(record, state, reason):
            record['events'].append({'state':state, 'at_claim':at, 'row_ref':cycle['row'],
                                     'input_prefix_sha256':digest, 'reason':reason})
        for name, context in list(active.items()):
            record, followed, touching = context
            low, high = Decimal(record['formation_low']), Decimal(record['formation_high'])
            age = int((t - dt.datetime.fromisoformat(record['created_start_claim'])).total_seconds() // period)
            up = record['side'] == 'UP'
            adverse = close < low if up else close > high
            favorable = close > high if up else close < low
            touch = bar_low <= high if up else bar_high >= low
            if adverse:
                emit(record, 'INVALIDATED', 'ADVERSE_CLOSE_OUTSIDE_FORMATION')
                record['status'] = 'INVALIDATED'; del active[name]
            elif age >= 5:
                emit(record, 'EXPIRED', 'FIVE_CONTIGUOUS_BARS')
                record['status'] = 'EXPIRED'; del active[name]
            elif not followed and favorable:
                emit(record, 'FOLLOW_THROUGH_HYPOTHESIS', 'FAVORABLE_CLOSE_OUTSIDE_FORMATION')
                active[name] = (record, True, False)
            elif followed:
                if touch and favorable and not touching:
                    emit(record, 'RETEST_HYPOTHESIS', 'TOUCH_AND_FAVORABLE_CLOSE')
                active[name] = (record, True, touch)
        for shape in cycle.get('patterns', []):
            if not isinstance(shape, dict): continue
            name = shape.get('name'); side = _DIRECTIONAL.get(name)
            if side is None or name in active or len(window) < _FORMATION_LENGTH[name]: continue
            formation = list(window)[-_FORMATION_LENGTH[name]:]
            formation_low = str(min(Decimal(item['low']) for _, item in formation))
            formation_high = str(max(Decimal(item['high']) for _, item in formation))
            evidence = {'account':account, 'asset':asset, 'market':'NORMAL', 'period_seconds':period,
                        'name':name, 'side':side, 'formation':formation, 'prefix_sha256':digest}
            record = {'id':_hash(evidence), 'account_context_claim':account, 'asset_claim':asset,
                      'market_type_claim':'NORMAL', 'period_seconds_claim':period, 'name':name, 'side':side,
                      'created_start_claim':cycle['timestamp'], 'creation_row_ref':cycle['row'],
                      'formation_low':formation_low, 'formation_high':formation_high,
                      'formation_row_refs':[row for row, _ in formation],
                      'classification':'HISTORICAL_UNVERIFIED_DIRECTIONAL_HYPOTHESIS',
                      'confirmation':'UNCONFIRMED', 'probability':None, 'decision':'BLOCK',
                      'status':'UNRESOLVED', 'events':[]}
            emit(record, 'CREATED', 'DIRECTIONAL_CANDLE_SHAPE')
            records.append(record); active[name] = (record, False, False)
            if len(records) > 4000: raise ValueError('too many directional hypotheses')
    return records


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
