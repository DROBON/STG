"""Historical disagreement episodes, based only on causally observed snapshots."""
import datetime as dt
import hashlib
import json


def disagreement_lifecycles(cycles, *, account, asset, period):
    episodes, active, previous = [], None, None
    for cycle in cycles:
        context = cycle.get('context_hypotheses', {}).get('multi_timeframe')
        if cycle.get('cycle') != 'ANALYZED' or not isinstance(context, dict) or 'evidence' not in context:
            active = previous = None
            continue
        start = dt.datetime.fromisoformat(cycle['timestamp'])
        if previous is not None and (start - previous).total_seconds() != period:
            active = None
        previous = start
        at = (start + dt.timedelta(seconds=period)).isoformat()
        status = context['status']
        if status == 'UNKNOWN':
            active = None  # Missing evidence cannot resolve or expire an episode.
            continue
        if active is not None:
            elapsed = (start - dt.datetime.fromisoformat(active['created_start'])).total_seconds() // period
            if status == 'AGREE':
                active['events'].append({'state':'INVALIDATED', 'at':at, 'reason':'AGREEMENT_OBSERVED', 'snapshot':context})
                active['status'] = 'INVALIDATED'; active = None
            elif elapsed >= 5:
                active['events'].append({'state':'EXPIRED', 'at':at, 'reason':'FIVE_CONTIGUOUS_BARS', 'snapshot':context})
                active['status'] = 'EXPIRED'; active = None
        if active is None and status == 'DISAGREE':
            identity = {'account':account, 'asset':asset, 'market':'NORMAL', 'period_seconds':period,
                        'created_start':cycle['timestamp'], 'creation_evidence_sha256':context['evidence_sha256']}
            ident = hashlib.sha256(json.dumps(identity, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('ascii')).hexdigest()
            active = {'id':ident, 'account_context_claim':account, 'asset_claim':asset, 'market_type_claim':'NORMAL',
                      'period_seconds':period, 'created_start':cycle['timestamp'],
                      'classification':'HISTORICAL_UNVERIFIED_MTF_DISAGREEMENT', 'confirmation':'UNCONFIRMED', 'decision':'BLOCK',
                      'events':[{'state':'CREATED', 'at':at, 'reason':'OPPOSING_CANDLE_BODIES', 'snapshot':context}], 'status':'UNRESOLVED'}
            episodes.append(active)
    return episodes
