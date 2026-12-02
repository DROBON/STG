"""Offline, hypothetical early-warning research, never a live signal engine.

Input is an already validated, per-account NORMAL-claim replay. No broker or
account is authenticated. Reports and hypothetical outcomes cannot authorize
trades, calibrate probabilities, or be interpreted as actual trading results.
"""
import datetime as dt
from decimal import Decimal
import hashlib
import math

if __package__:
    from .candle_intelligence import PERSONAL_FOREX_CANDIDATES, PERSONAL_PERIODS
else:
    from candle_intelligence import PERSONAL_FOREX_CANDIDATES, PERSONAL_PERIODS

MODEL = 'early-shape-research-1'
HORIZONS = (60, 180, 300, 900, 1800)


def _pressure(cycle):
    """Return (knowledge, direction) from only this completed replay cycle."""
    m = cycle.get('microstructure', {})
    technical = cycle.get('market_research', {}).get('technical', {})
    seq = cycle.get('sequence', {}).get('5', {})
    e9, e20, e50, rsi = (technical.get(k) for k in ('ema_9','ema_20','ema_50','rsi_14'))
    if not (all(type(x) in (int, float) and math.isfinite(x) for x in (e9, e20, e50, rsi)) and
            seq.get('status') == 'AVAILABLE' and type(m.get('abnormal_range')) is bool):
        return False, None
    up = e9 > e20 > e50 and rsi > 55 and seq.get('bullish', 0) >= 4 and m.get('direction') == 'BULLISH'
    down = e9 < e20 < e50 and rsi < 45 and seq.get('bearish', 0) >= 4 and m.get('direction') == 'BEARISH'
    opposing = any(x.get('state') == 'OPPOSING_CROSS_SHAPE' for x in cycle.get('pattern_followup', []))
    return True, ('UP' if up else 'DOWN' if down else None) if not m['abnormal_range'] and not opposing else None


def historical_context_hypotheses(cycle, prior):
    """Current closed-bar shapes, strictly descriptive and never live signals.

    Call only on the same validated contiguous personal replay segment. Missing
    indicators or another timeframe are UNKNOWN, not negative evidence.
    """
    hints = []
    def add(category, evidence):
        hints.append({'category':category, 'evidence':evidence, 'classification':'HISTORICAL_UNVERIFIED_HYPOTHESIS',
                      'confirmation':'UNCONFIRMED', 'decision':'BLOCK', 'probability':None})
    current = cycle.get('market_research', {}).get('technical', {})
    previous = prior.get('market_research', {}).get('technical', {}) if prior else {}
    now_macd = current.get('macd'); old_macd = previous.get('macd')
    if isinstance(now_macd, dict) and isinstance(old_macd, dict):
        a, b = old_macd.get('histogram'), now_macd.get('histogram')
        if all(type(x) in (int,float) and math.isfinite(x) for x in (a,b)) and ((a < 0 <= b) or (a > 0 >= b)):
            add('MOMENTUM_SHIFT', 'MACD_HISTOGRAM_ZERO_CROSS')
    names = {p.get('name') for p in cycle.get('patterns', []) if isinstance(p, dict)}
    if names.intersection({'HAMMER_OR_BULLISH_PIN_SHAPE','SHOOTING_STAR_OR_BEARISH_PIN_SHAPE',
                           'MORNING_STAR_SHAPE','EVENING_STAR_SHAPE','BULLISH_ENGULFING','BEARISH_ENGULFING'}):
        add('POSSIBLE_REVERSAL', 'UNCONFIRMED_CANDLE_SHAPE')
    causal = cycle.get('causal_context', {})
    events = {x.get('kind') for x in causal.get('events', []) if isinstance(x, dict)}
    if events.intersection({'BOS_SHAPE','CHOCH_SHAPE','CLOSE_CROSS_SHAPE'}): add('POSSIBLE_BREAKOUT', 'PRIOR_PIVOT_CLOSE_CROSS')
    if events.intersection({'FAILED_BREAK_SHAPE','WICK_REJECTION_SHAPE'}): add('FALSE_BREAKOUT_RISK', 'FAILED_CROSS_OR_WICK_REJECTION')
    if cycle.get('context', {}).get('regime') in ('CHOPPY','SIDEWAYS_OR_MIXED'):
        add('SIDEWAYS_RANGE', 'TEN_BAR_RANGE_HEURISTIC')
    zones = causal.get('zones', [])
    if any(isinstance(z, dict) and z.get('current_relation') in ('RETEST_FROM_ABOVE_SHAPE','RETEST_FROM_BELOW_SHAPE','RANGE_TOUCH') for z in zones):
        add('SUPPORT_RESISTANCE_REACTION', 'PRIOR_PIVOT_ZONE_CONTACT')
    return {'classification':'HISTORICAL_UNVERIFIED_RESEARCH', 'hints':hints,
            'multi_timeframe':{'status':'UNKNOWN', 'reason':'INDEPENDENT_TIMEFRAME_NOT_SUPPLIED'},
            'decision':'BLOCK', 'probability':None}


def historical_hypotheses(cycles, *, asset, account_context, period, input_digest, horizon_seconds=300, allow_unknown_research=False):
    if (type(allow_unknown_research) is not bool or not isinstance(cycles, list) or len(cycles) > 2000 or
            account_context not in (('DEMO', 'REAL', 'UNKNOWN') if allow_unknown_research else ('DEMO', 'REAL')) or
            not isinstance(asset, str) or asset not in PERSONAL_FOREX_CANDIDATES or type(period) is not int or period not in PERSONAL_PERIODS or
            type(horizon_seconds) is not int or horizon_seconds not in HORIZONS or
            not isinstance(input_digest, str) or len(input_digest) != 64 or any(c not in '0123456789abcdef' for c in input_digest)):
        raise ValueError('invalid hypothesis request')
    if horizon_seconds < period or horizon_seconds % period:
        return {'status':'DISABLED_TIMEFRAME_MAPPING', 'records':[], 'probability':None,
                'reason':'Horizon must be an integer number of complete input candles.'}
    bars_ahead = horizon_seconds // period
    records, active_direction, next_free = [], None, -1
    prefix = hashlib.sha256()
    for i, cycle in enumerate(cycles):
        if not isinstance(cycle, dict) or cycle.get('decision') != 'BLOCK':
            raise ValueError('unexpected research cycle')
        if cycle.get('cycle') != 'ANALYZED':
            active_direction = None
            prefix = hashlib.sha256()
            continue
        m = cycle.get('microstructure', {})
        try:
            prefix.update(('|'.join(str(cycle['timestamp']) if k == 'timestamp' else str(m[k])
                                    for k in ('timestamp','open','high','low','close')) + '\n').encode('ascii'))
        except (KeyError, UnicodeError) as exc:
            raise ValueError('invalid research candle') from exc
        _, direction = _pressure(cycle)
        if direction is None:
            active_direction = None
            continue
        if direction == active_direction or i < next_free:
            active_direction = direction
            continue
        active_direction = direction
        # Reserve the whole horizon even when its future bars are absent/invalid.
        next_free = i + bars_ahead
        stamp = dt.datetime.fromisoformat(cycle['timestamp'])
        prediction_at = stamp + dt.timedelta(seconds=period)
        expires = prediction_at + dt.timedelta(seconds=horizon_seconds)
        # Prefix digest excludes all future rows, so appending future data does
        # not alter the identity or evidence of an existing hypothesis.
        identity = f'{MODEL}|{account_context}|{asset}|{period}|{horizon_seconds}|{prefix.hexdigest()}|{prediction_at.isoformat()}|{direction}'
        record = {'prediction_id':hashlib.sha256(identity.encode('ascii')).hexdigest(),
                  'account_context_claim':account_context, 'market_type_claim':'NORMAL', 'asset_claim':asset,
                  'period_seconds':period, 'prediction_at':prediction_at.isoformat(), 'expiry':expires.isoformat(),
                  'horizon_seconds':horizon_seconds, 'category':'Early Bullish' if direction == 'UP' else 'Early Bearish',
                  'direction_hypothesis':direction, 'classification':'HYPOTHETICAL_UNVERIFIED_IMPORT',
                  'state':'EXPERIMENTAL_RESEARCH_ONLY', 'decision':'BLOCK', 'probability':None,
                  'calibration_status':'INSUFFICIENT_VALIDATION', 'model_version':MODEL,
                  'evidence':{'trend':'EMA_9_20_50_ORDER', 'momentum':'RSI_14', 'formation':'FOUR_OF_FIVE_AND_CURRENT_BODY',
                              'volatility':'NO_ABNORMAL_RANGE_FLAG', 'conflict':'NO_OPPOSING_PATTERN_CROSS',
                              'input_prefix_sha256':prefix.hexdigest(), 'reference_close_claim':m['close'],
                              'reference_source':'USER_CSV_UNVERIFIED'},
                  'invalidation':'Trend, momentum or formation no longer agrees; never a confirmed setup.',
                  'outcome':{'classification':'HYPOTHETICAL_ONLY', 'result':'UNKNOWN', 'reason':'FUTURE_CANDLE_UNAVAILABLE'}}
        # This outcome is descriptive offline replay only. Never call it WIN/LOSS.
        j = i + bars_ahead
        if j < len(cycles):
            window = cycles[i+1:j+1]
            valid = all(isinstance(x, dict) and x.get('cycle') == 'ANALYZED' and x.get('decision') == 'BLOCK' for x in window)
            if valid:
                try:
                    times = [dt.datetime.fromisoformat(x['timestamp']) for x in window]
                    valid = all((t - stamp).total_seconds() == period * (n+1) for n,t in enumerate(times))
                    start, end = Decimal(m['close']), Decimal(window[-1]['microstructure']['close'])
                    if not start.is_finite() or not end.is_finite() or start <= 0 or end <= 0:
                        valid = False
                except (KeyError, TypeError, ValueError, ArithmeticError):
                    valid = False
            if valid:
                movement = end - start
                outcome = ('DRAW' if movement == 0 else 'CORRECT' if (movement > 0) == (direction == 'UP') else 'INCORRECT')
                record['outcome'] = {'classification':'HYPOTHETICAL_ONLY', 'result':outcome,
                                     'reason':'IMPORTED_CLOSE_TO_CLOSE_NO_COSTS'}
            else:
                record['outcome']['reason'] = 'MISSING_INVALID_OR_NONCONTIGUOUS_FUTURE_CANDLE'
        # These are deterministic transitions in this *imported* replay, not a
        # live alert and not a broker-confirmed event. A gap or missing evidence
        # leaves the record unresolved, never invents expiry or invalidation.
        events = [{'state':'CREATED', 'event_at':prediction_at.isoformat(), 'reason':'HYPOTHESIS_RECORDED',
                   'evidence_sha256':record['evidence']['input_prefix_sha256']}]
        evidence_hash = prefix.copy()
        for step, future in enumerate(cycles[i+1:i+bars_ahead+1], 1):
            if not isinstance(future, dict) or future.get('cycle') != 'ANALYZED' or future.get('decision') != 'BLOCK':
                break
            try:
                future_time = dt.datetime.fromisoformat(future['timestamp'])
                if (future_time - stamp).total_seconds() != step * period:
                    break
                fm = future['microstructure']
                evidence_hash.update(('|'.join(str(future['timestamp']) if k == 'timestamp' else str(fm[k])
                                               for k in ('timestamp','open','high','low','close')) + '\n').encode('ascii'))
            except (KeyError, TypeError, ValueError, UnicodeError, OverflowError):
                break
            close_at = future_time + dt.timedelta(seconds=period)
            known, following = _pressure(future)
            if close_at >= expires:
                event = {'state':'EXPIRED', 'event_at':expires.isoformat(), 'reason':'HORIZON_REACHED_IN_IMPORT',
                         'evidence_sha256':evidence_hash.hexdigest()}
            elif known and following != direction:
                event = {'state':'INVALIDATED', 'event_at':close_at.isoformat(), 'reason':'PRESSURE_CONDITIONS_CHANGED',
                         'evidence_sha256':evidence_hash.hexdigest()}
            elif not known:
                break
            else:
                continue
            events.append(event)
            break
        record['lifecycle'] = {'classification':'HISTORICAL_UNVERIFIED_REPLAY', 'events':events,
                               'status':events[-1]['state'] if len(events) > 1 else 'UNRESOLVED'}
        records.append(record)
    return {'status':'EXPERIMENTAL_UNVERIFIED', 'records':records, 'probability':None,
            'limitations':'Historical user claims only; no verified account/source, live warning, execution, profitability or probability. Horizons remain experimental.'}
