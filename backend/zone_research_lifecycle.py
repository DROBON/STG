"""Historical lifecycle for prior-pivot zones, not validated market levels.

Supply/demand are explicitly labelled pivot-zone proxies, not inferred orders,
institutional liquidity or proof of a source. Gaps leave zones unresolved.
"""
import datetime as dt
import hashlib
import json
from decimal import Decimal


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('ascii')).hexdigest()


def zone_lifecycles(cycles, *, account, asset, period):
    records, active, seen = [], {}, set()
    prefix = hashlib.sha256(); previous = None
    for cycle in cycles:
        if cycle.get('cycle') != 'ANALYZED':
            active.clear(); seen.clear(); previous = None; prefix = hashlib.sha256()
            continue
        t = dt.datetime.fromisoformat(cycle['timestamp'])
        if previous is not None and (t - previous).total_seconds() != period:
            active.clear(); seen.clear(); prefix = hashlib.sha256()
        previous = t
        m = cycle['microstructure']
        candle = {'timestamp':cycle['timestamp'], **{k:m[k] for k in ('open','high','low','close')}}
        prefix.update((json.dumps(candle, sort_keys=True, separators=(',', ':'), ensure_ascii=True) + '\n').encode('ascii'))
        digest, at = prefix.hexdigest(), (t + dt.timedelta(seconds=period)).isoformat()
        high, low, close = (Decimal(m[k]) for k in ('high','low','close'))
        def emit(record, state, reason):
            record['events'].append({'state':state,'at':at,'reason':reason,'evidence_sha256':digest,'candle':candle})
        for key, current in list(active.items()):
            record, touching, rejections = current
            lower, upper = Decimal(record['lower']), Decimal(record['upper'])
            support = record['kind'] in ('SUPPORT','DEMAND_PROXY')
            broken = close < lower if support else close > upper
            elapsed = int((t - dt.datetime.fromisoformat(record['created_start'])).total_seconds() // period)
            contact = low <= upper and high >= lower
            if broken:
                emit(record,'BREAKOUT','CLOSE_THROUGH_ADVERSE_BOUNDARY')
                emit(record,'INVALIDATED','CLOSE_THROUGH_ADVERSE_BOUNDARY')
                record['status'] = 'INVALIDATED'; del active[key]
            elif elapsed >= 20:
                emit(record,'EXPIRED','TWENTY_CONTIGUOUS_BARS')
                record['status'] = 'EXPIRED'; del active[key]
            else:
                if contact and not touching:
                    emit(record,'RETEST','NEW_RANGE_INTERSECTION')
                    if (support and close > upper) or (not support and close < lower):
                        emit(record,'REJECTION','CLOSE_AWAY_FROM_ZONE')
                        rejections += 1
                record['strength'] = min(100, record['pivot_count'] + rejections)
                active[key] = (record, contact, rejections)
        for zone in cycle.get('causal_context', {}).get('zones', []):
            if not isinstance(zone, dict) or zone.get('kind') not in ('SUPPORT','RESISTANCE'): continue
            lower, upper = Decimal(zone['lower']), Decimal(zone['upper'])
            count = zone['pivot_count']
            if type(count) is not int or count < 1 or lower <= 0 or upper < lower: continue
            kinds = ('SUPPORT','DEMAND_PROXY') if zone['kind'] == 'SUPPORT' else ('RESISTANCE','SUPPLY_PROXY')
            for kind in kinds:
                key = (kind, str(lower), str(upper))
                if key in seen: continue
                seen.add(key)
                support = kind in ('SUPPORT','DEMAND_PROXY')
                if (support and close < lower) or (not support and close > upper): continue
                evidence = {'zone':zone, 'candle':candle, 'input_prefix_sha256':digest}
                identity = {'account':account,'asset':asset,'market':'NORMAL','period_seconds':period,'kind':kind,
                            'lower':str(lower),'upper':str(upper),'created_start':cycle['timestamp'],'evidence':evidence}
                record = {'id':_hash(identity), 'account_context_claim':account,'asset_claim':asset,'market_type_claim':'NORMAL',
                          'period_seconds':period,'kind':kind,'lower':str(lower),'upper':str(upper),'pivot_count':count,
                          'created_start':cycle['timestamp'],'evidence':evidence,'strength':min(100,count),
                          'classification':'HISTORICAL_UNVERIFIED_PIVOT_ZONE', 'confirmation':'UNCONFIRMED','decision':'BLOCK',
                          'events':[{'state':'CREATED','at':at,'reason':'PRIOR_PIVOT_CLUSTER', 'evidence_sha256':digest,'candle':candle}],
                          'status':'UNRESOLVED'}
                records.append(record); active[key] = (record, low <= upper and high >= lower, 0)
                if len(records) > 4000: raise ValueError('too many zone lifecycle records; narrow import')
    return records
