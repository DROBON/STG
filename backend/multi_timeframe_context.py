"""Causal, unconfirmed comparison of separately supplied historical candle claims.

This is an opt-in, in-memory research primitive, not a feed, a persistence
layer, or an input to the signal gates. Labels and bar closure are claims.
"""
import datetime as dt
import hashlib
import json

if __package__:
    from .candle_intelligence import PERSONAL_FOREX_CANDIDATES, PERSONAL_PERIODS, parse_row, timestamp
else:
    from candle_intelligence import PERSONAL_FOREX_CANDIDATES, PERSONAL_PERIODS, parse_row, timestamp


def compare_closed_bars(streams, *, account_context, asset, as_of, allow_unknown_research=False):
    """Compare the most recent *closed* bar in each claimed timeframe.

    Each stream supplies its own identity and rows. Require an exact current
    closed interval, not a stale substitute; incomplete/future bars never enter
    the evidence. Result is descriptive candle-body agreement, not trend or
    source verification. Separate inputs do not establish independent sources or
    verified timeframes. Missing/neutral evidence is UNKNOWN; agreement or
    disagreement describes claims only, never live confirmation. The evidence
    hash is reproducibility only, not authentication.
    """
    if (type(allow_unknown_research) is not bool or account_context not in (('DEMO', 'REAL', 'UNKNOWN') if allow_unknown_research else ('DEMO', 'REAL')) or not isinstance(asset, str) or asset not in PERSONAL_FOREX_CANDIDATES or
            not isinstance(streams, list) or not 2 <= len(streams) <= 7):
        raise ValueError('invalid comparison scope')
    cutoff = timestamp(as_of)
    epoch = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)
    evidence, seen = [], set()
    for stream in streams:
        if not isinstance(stream, dict):
            raise ValueError('invalid stream')
        period, rows = stream.get('period_seconds'), stream.get('rows')
        if (type(period) is not int or period not in PERSONAL_PERIODS or period in seen or
                stream.get('account_context') != account_context or stream.get('asset') != asset or
                stream.get('market_type') != 'NORMAL' or not isinstance(rows, list) or len(rows) > 500):
            raise ValueError('invalid or conflicting stream identity')
        seen.add(period)
        latest_start = epoch + dt.timedelta(seconds=((cutoff - epoch) // dt.timedelta(seconds=period) - 1) * period)
        selected, previous = None, None
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError('invalid row')
            # Identity checks cover the entire input, including unused future rows.
            for key, expected in (('account_context', account_context), ('asset', asset),
                                  ('market_type', 'NORMAL'), ('timeframe_seconds', period)):
                if key in row and str(row[key]) != str(expected):
                    raise ValueError('conflicting row identity')
            start = timestamp(row.get('datetime'))
            if start + dt.timedelta(seconds=period) > cutoff:
                continue  # No future OHLC participates in analysis or evidence.
            candle = parse_row(row, period)
            if previous is not None and candle['t'] <= previous:
                raise ValueError('duplicate or reordered closed candles')
            previous = candle['t']
            if candle['t'] == latest_start:
                selected = candle
        if selected is None:
            evidence.append({'period_seconds':period, 'status':'UNKNOWN', 'reason':'LATEST_CLOSED_CANDLE_MISSING'})
            continue
        direction = 'UP' if selected['c'] > selected['o'] else 'DOWN' if selected['c'] < selected['o'] else 'NEUTRAL'
        evidence.append({'period_seconds':period, 'status':'AVAILABLE', 'start':selected['t'].isoformat(),
                         'end':(selected['t'] + dt.timedelta(seconds=period)).isoformat(),
                         'open':str(selected['o']), 'high':str(selected['h']), 'low':str(selected['l']),
                         'close':str(selected['c']), 'body_direction':direction})
    evidence.sort(key=lambda item: item['period_seconds'])
    directions = [item.get('body_direction') for item in evidence]
    if any(d not in ('UP', 'DOWN') for d in directions):
        status, reason = 'UNKNOWN', 'MISSING_OR_NEUTRAL_CANDLE'
    elif len(set(directions)) > 1:
        status, reason = 'DISAGREE', 'OPPOSING_CANDLE_BODIES'
    else:
        status, reason = 'AGREE', 'MATCHING_CANDLE_BODIES'
    snapshot = {'account_context_claim':account_context, 'asset_claim':asset, 'market_type_claim':'NORMAL',
                'as_of':cutoff.isoformat(), 'candles':evidence}
    digest = hashlib.sha256(json.dumps(snapshot, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('ascii')).hexdigest()
    return {'status':status, 'reason':reason, 'classification':'HISTORICAL_UNVERIFIED_RESEARCH',
            'confirmation':'UNCONFIRMED', 'decision':'BLOCK', 'probability':None,
            'evidence':snapshot, 'evidence_sha256':digest,
            'limitations':'Single candle bodies only; source, account, prices and closure are unverified claims.'}
