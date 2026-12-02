"""Bounded condition evaluation for the existing 28-gate contract.

This evaluates supplied evidence, it does NOT authenticate evidence or authorize
signals. Callers must create evidence in-process from independently verified
sources, never from untrusted requests. The existing bridge has no such source
and supplies only UNVERIFIED accessibility evidence; its decision is WAIT.
Synthetic VERIFIED fixtures exercise the rules, not broker compatibility.
"""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import math
import re

if __package__:
    from .critical_gates import DUAL_GATE_IDS, dual_blocking_gates
else:
    from critical_gates import DUAL_GATE_IDS, dual_blocking_gates

PAIR = re.compile(r'^[A-Z]{3}/[A-Z]{3,4}$')


@dataclass(frozen=True)
class Evidence:
    values: dict
    observed_at: float
    quality: str
    source: str
    frame_id: int | None = None
    candle_ref: str | None = None


def number(x):
    if isinstance(x, bool) or not isinstance(x, (str, int, float, Decimal)) or len(str(x)) > 40:
        raise ValueError('invalid number')
    try:
        n = Decimal(str(x))
        if not n.is_finite() or len(n.as_tuple().digits) > 30 or abs(n.adjusted()) > 12 or n.as_tuple().exponent < -20:
            raise ValueError('invalid number')
        return n
    except InvalidOperation as exc:
        raise ValueError('invalid number') from exc


def integer(x, low=0, high=2**53):
    if type(x) is not int or not low <= x <= high:
        raise ValueError('invalid integer')
    return x


def text(x, allowed=None):
    if not isinstance(x, str) or not x or len(x) > 128:
        raise ValueError('invalid text')
    if allowed is not None and x not in allowed:
        raise ValueError('unknown value')
    return x


def boolean(x):
    if type(x) is not bool:
        raise ValueError('invalid boolean')
    return x


def pair(x):
    if not isinstance(x, str) or PAIR.fullmatch(x) is None:
        raise ValueError('invalid pair')
    return x


def direction(x):
    return text(x, ('UP', 'DOWN'))


def target(v, p):
    return text(v['expected_package']) == text(v['observed_package']) and boolean(v['foreground']) and boolean(v['chart_detected'])


def verified_pair(v, p):
    return pair(v['expected_pair']) == pair(v['observed_pair'])


def timeframe(v, p):
    return integer(v['expected_seconds'], 1, 86400) == integer(v['observed_seconds'], 1, 86400)


def classification(v, p):
    kinds = ('NORMAL', 'OTC')
    return text(v['header_type'], kinds) == text(v['source_type'], kinds)


def engine_match(v, p):
    kind = text(v['market_type'], ('NORMAL', 'OTC'))
    return text(v['engine'], ('REAL', 'OTC')) == ('REAL' if kind == 'NORMAL' else 'OTC')


def source_quality(v, p):
    return boolean(v['authorized']) and boolean(v['broker_compatible']) and boolean(v['integrity_checked'])


def time_fresh(v, p):
    age = number(v['now']) - number(v['time'])
    maximum = number(p['max_age_seconds'])
    if maximum <= 0:
        raise ValueError('invalid age policy')
    return Decimal(0) <= age <= maximum


def screen_current(v, p):
    return integer(v['frame_id'], 1) > 0 and boolean(v['foreground']) and time_fresh(v, p)


def extraction(v, p):
    kind = text(v['classification'], ('VERIFIED', 'SCREEN_ESTIMATED', 'UNVERIFIED', 'INVALID', 'UNKNOWN'))
    if kind in ('SCREEN_ESTIMATED', 'UNVERIFIED', 'UNKNOWN'):
        return None
    return kind == 'VERIFIED' and not boolean(v['clipped'])


def candle(v, p):
    op, hi, lo, close = (number(v[k]) for k in ('open', 'high', 'low', 'close'))
    if min(op, hi, lo, close) <= 0 or hi < max(op, lo, close) or lo > min(op, hi, close):
        return False
    quality = text(v['classification'], ('VERIFIED', 'SCREEN_ESTIMATED', 'UNVERIFIED', 'INVALID', 'UNKNOWN'))
    if quality == 'INVALID':
        return False
    if quality != 'VERIFIED':
        return None
    closure = text(v['closure'], ('CLOSED', 'FORMING', 'UNKNOWN'))
    return True if closure == 'CLOSED' else False if closure == 'FORMING' else None


def continuity(v, p):
    period = integer(v['period_seconds'], 1, 86400)
    stamps = v['timestamps']
    if not isinstance(stamps, (list, tuple)) or not 2 <= len(stamps) <= 500:
        raise ValueError('insufficient sequence')
    stamps = [integer(x, 0) for x in stamps]
    return all(t % period == 0 for t in stamps) and all(b - a == period for a, b in zip(stamps, stamps[1:]))


def price_conflict(v, p):
    a, b, tolerance = number(v['source_price']), number(v['screen_price']), number(p['price_tolerance'])
    if a <= 0 or b <= 0 or tolerance < 0:
        raise ValueError('invalid price or tolerance')
    return abs(a - b) <= tolerance


def pattern(v, p):
    return integer(v['pattern_count'], 0, 500) > 0


def confirmation(v, p):
    pattern_id, confirm_id = text(v['pattern_id']), text(v['confirmation_pattern_id'])
    return pattern_id == confirm_id and number(v['confirmation_time']) > number(v['pattern_time']) and boolean(v['confirmed'])


def structure(v, p):
    return integer(v['confirmed_pivots'], 0, 500) >= integer(p['minimum_pivots'], 2, 500) and direction(v['structure_direction']) == direction(v['candidate_direction'])


def regime(v, p):
    regime_name = text(v['regime'], ('TREND', 'RANGE', 'COMPRESSION', 'EXPANSION'))
    allowed = p['allowed_regimes']
    if not isinstance(allowed, (list, tuple)) or not allowed or any(x not in ('TREND', 'RANGE', 'COMPRESSION', 'EXPANSION') for x in allowed):
        raise ValueError('missing regime policy')
    return regime_name in allowed


def zone_risk(v, p):
    price, lo, hi = (number(v[k]) for k in ('price', 'zone_low', 'zone_high'))
    min_distance = number(p['minimum_zone_distance'])
    if price <= 0 or lo <= 0 or hi < lo or min_distance < 0:
        raise ValueError('invalid zone')
    side = direction(v['candidate_direction'])
    if lo <= price <= hi:
        return False
    if (side == 'UP' and hi < price) or (side == 'DOWN' and lo > price):
        return True
    distance = lo - price if side == 'UP' else price - hi
    return distance >= min_distance


def rejection_breakout(v, p):
    text(v['event'], ('REJECTION', 'BREAKOUT'))
    return boolean(v['confirmed']) and direction(v['event_direction']) == direction(v['candidate_direction'])


def direction_conflict(v, p):
    candidate = direction(v['candidate_direction'])
    directions = v['evidence_directions']
    if not isinstance(directions, (list, tuple)) or not 1 <= len(directions) <= 20:
        raise ValueError('missing direction evidence')
    return all(direction(x) == candidate for x in directions)


def entry_timing(v, p):
    signal, now, expiry = (number(v[k]) for k in ('signal_time', 'now', 'expiry_time'))
    maximum = number(p['max_entry_delay_seconds'])
    if maximum < 0 or expiry <= signal:
        raise ValueError('invalid entry policy')
    return signal <= now < expiry and now - signal <= maximum


def final_rescan(v, p):
    a, b = integer(v['analysis_frame'], 1), integer(v['rescan_frame'], 1)
    revisions = (integer(v['analysis_revision'], 0), integer(v['rescan_revision'], 0), integer(v['current_revision'], 0))
    same_market = (pair(v['analysis_pair']) == pair(v['rescan_pair']) and
                   text(v['analysis_market'], ('NORMAL', 'OTC')) == text(v['rescan_market'], ('NORMAL', 'OTC')) and
                   integer(v['analysis_period'], 1, 86400) == integer(v['rescan_period'], 1, 86400))
    same_candle_scale = (text(v['analysis_candle_id']) == text(v['rescan_candle_id']) and
                         text(v['analysis_scale_id']) == text(v['rescan_scale_id']))
    return (b > a and len(set(revisions)) == 1 and same_market and same_candle_scale and
            boolean(v['ocr_rechecked']) and boolean(v['candle_rechecked']) and time_fresh(v, p))


def final_candle(v, p):
    # Equality of scale IDs is a prerequisite, not evidence that the scale is correct.
    first, second = v['analysis_ohlc'], v['rescan_ohlc']
    if not isinstance(first, dict) or not isinstance(second, dict):
        raise ValueError('invalid candles')
    first_valid = candle({**first, 'closure': 'CLOSED', 'classification': v['analysis_classification']}, p)
    second_valid = candle({**second, 'closure': 'CLOSED', 'classification': v['rescan_classification']}, p)
    if first_valid is False or second_valid is False:
        return False
    if first_valid is not True or second_valid is not True:
        return None
    tolerance = number(p['price_tolerance'])
    if tolerance < 0:
        raise ValueError('invalid tolerance')
    prices_match = all(abs(number(first[k]) - number(second[k])) <= tolerance for k in ('open', 'high', 'low', 'close'))
    return (text(v['analysis_candle_id']) == text(v['rescan_candle_id']) and
            text(v['analysis_scale_id']) == text(v['rescan_scale_id']) and prices_match and boolean(v['closed']))


def invalidation(v, p):
    return not boolean(v['invalidated']) and text(v['analysis_id']) == text(v['current_analysis_id'])


def expiry(v, p):
    period, bars = integer(v['period_seconds'], 1, 86400), integer(p['expiry_bars'], 1, 100)
    start, end = number(v['signal_time']), number(v['expiry_time'])
    return end - start == period * bars


def otc_calibration(v, p):
    kind = text(v['market_type'], ('NORMAL', 'OTC'))
    if kind == 'NORMAL':
        return 'NOT_APPLICABLE'
    return (text(v['calibration_market'], ('NORMAL', 'OTC')) == 'OTC' and
            integer(v['sample_count'], 0, 100000000) >= integer(p['minimum_otc_samples'], 1, 100000000) and
            text(v['model_version']) == text(v['calibration_model_version']))


def model_revision(v, p):
    return (text(v['model_version']) == text(v['current_model_version']) and
            integer(v['analysis_revision'], 0) == integer(v['current_revision'], 0) and
            integer(v['analysis_frame'], 1) == integer(v['current_analysis_frame'], 1))


RULES = {
    'TARGET_APP_CHART': target, 'PAIR_VERIFIED': verified_pair, 'TIMEFRAME_VERIFIED': timeframe,
    'MARKET_CLASSIFICATION': classification, 'ENGINE_MATCH': engine_match, 'SOURCE_QUALITY': source_quality,
    'DATA_FRESHNESS': time_fresh, 'SCREEN_CURRENT': screen_current, 'EXTRACTION_QUALITY': extraction,
    'CANDLE_INTEGRITY': candle, 'MISSING_DATA': continuity, 'SOURCE_SCREEN_CONFLICT': price_conflict,
    'PATTERN_EVIDENCE': pattern, 'PATTERN_CONFIRMATION': confirmation, 'STRUCTURE': structure,
    'REGIME': regime, 'SUPPORT_RESISTANCE_RISK': zone_risk, 'REJECTION_BREAKOUT': rejection_breakout,
    'DIRECTIONAL_CONFLICT': direction_conflict, 'OPPOSING_ZONE_RISK': zone_risk, 'ENTRY_TIMING': entry_timing,
    'SIGNAL_FRESHNESS': time_fresh, 'FINAL_RESCAN': final_rescan, 'FINAL_PRICE_CANDLE_REVALIDATION': final_candle,
    'INVALIDATION': invalidation, 'EXPIRY_TIMEFRAME': expiry, 'OTC_CALIBRATION': otc_calibration,
    'MODEL_ANALYSIS_REVISION': model_revision,
}


REQUIREMENTS = {
    'TARGET_APP_CHART': 'Foreground observed package matches expected package and chart is recognized',
    'PAIR_VERIFIED': 'Independently observed and expected pair agree',
    'TIMEFRAME_VERIFIED': 'Independently observed and expected timeframe agree',
    'MARKET_CLASSIFICATION': 'Independent header and source market classifications agree',
    'ENGINE_MATCH': 'Selected engine matches market classification',
    'SOURCE_QUALITY': 'Authorized broker-compatible source with integrity check',
    'DATA_FRESHNESS': 'Source observation age is within approved maximum',
    'SCREEN_CURRENT': 'Foreground frame exists and is within approved maximum age',
    'EXTRACTION_QUALITY': 'Verified extraction, not clipped or screen-estimated',
    'CANDLE_INTEGRITY': 'Positive valid OHLC and closed candle',
    'MISSING_DATA': 'Aligned consecutive candle intervals without duplicates or gaps',
    'SOURCE_SCREEN_CONFLICT': 'Source and screen prices agree within approved tolerance',
    'PATTERN_EVIDENCE': 'At least one pattern exists',
    'PATTERN_CONFIRMATION': 'Same pattern is confirmed after its formation',
    'STRUCTURE': 'Minimum approved confirmed pivots and aligned structure direction',
    'REGIME': 'Observed regime is within approved policy',
    'SUPPORT_RESISTANCE_RISK': 'Price outside opposing zone by approved distance',
    'REJECTION_BREAKOUT': 'Confirmed event agrees with candidate direction',
    'DIRECTIONAL_CONFLICT': 'Nonempty supporting directions agree with candidate',
    'OPPOSING_ZONE_RISK': 'Price outside opposing zone by approved distance',
    'ENTRY_TIMING': 'Entry inside approved delay and before expiry',
    'SIGNAL_FRESHNESS': 'Signal age within approved maximum',
    'FINAL_RESCAN': 'New fresh frame matches revision, market, timeframe, candle and scale; OCR/candle rechecked',
    'FINAL_PRICE_CANDLE_REVALIDATION': 'Closed candle and scale match with all OHLC within approved tolerance',
    'INVALIDATION': 'Analysis identity is unchanged and not invalidated',
    'EXPIRY_TIMEFRAME': 'Expiry equals approved number of timeframe bars',
    'OTC_CALIBRATION': 'OTC-specific sample minimum and model version match',
    'MODEL_ANALYSIS_REVISION': 'Model, analysis revision and analysis frame match current state',
}


def evaluate_gates(evidence, now, policy):
    """Run all 28 checks. PASS is scoped to caller-provided evidence, never authorization.

    Empty, stale, malformed or unverified positive evidence becomes UNKNOWN;
    explicit contradictions fail closed. Every critical NA remains blocking.
    `now` and evidence timestamps use the same UTC-seconds clock. No data from
    a client may be converted into VERIFIED evidence without independent proof.
    """
    if not isinstance(evidence, dict) or not isinstance(policy, dict) or set(evidence) - set(DUAL_GATE_IDS):
        raise ValueError('invalid evidence collection')
    if type(now) not in (int, float) or not math.isfinite(now):
        raise ValueError('invalid evaluation time')
    maximum = policy.get('max_evidence_age_seconds')
    if type(maximum) not in (int, float) or not math.isfinite(maximum) or not 0 < maximum <= 300:
        raise ValueError('invalid evidence age policy')
    gates = []
    for gate_id in DUAL_GATE_IDS:
        item = evidence.get(gate_id)
        status, reason, source, frame, candle_ref, stamp = 'UNKNOWN', 'Evidence unavailable', None, None, None, None
        if isinstance(item, Evidence):
            try:
                if (not isinstance(item.values, dict) or len(item.values) > 24 or item.quality not in ('VERIFIED', 'UNVERIFIED') or
                    type(item.observed_at) not in (int, float) or not math.isfinite(item.observed_at) or
                    not isinstance(item.source, str) or not 1 <= len(item.source) <= 80 or
                    (item.frame_id is not None and (type(item.frame_id) is not int or item.frame_id <= 0)) or
                    (item.candle_ref is not None and (not isinstance(item.candle_ref, str) or not 1 <= len(item.candle_ref) <= 128))):
                    raise ValueError('malformed evidence')
                source, frame, candle_ref, stamp = item.source, item.frame_id, item.candle_ref, item.observed_at
                if not 0 <= now - item.observed_at <= maximum:
                    reason = 'Evidence stale or in the future'
                else:
                    values = dict(item.values)
                    values['now'] = now  # Caller evidence cannot choose the evaluation clock.
                    frame_key = {'SCREEN_CURRENT': 'frame_id', 'FINAL_RESCAN': 'rescan_frame',
                                 'MODEL_ANALYSIS_REVISION': 'current_analysis_frame'}.get(gate_id)
                    if frame_key is not None and (item.frame_id is None or item.frame_id != values.get(frame_key)):
                        raise ValueError('frame reference mismatch')
                    if gate_id in ('FINAL_RESCAN', 'FINAL_PRICE_CANDLE_REVALIDATION') and (item.frame_id is None or
                            item.candle_ref is None or item.candle_ref != values.get('rescan_candle_id')):
                        raise ValueError('candle reference mismatch')
                    outcome = RULES[gate_id](values, policy)
                    if outcome is False:
                        status, reason = 'FAIL', f'{gate_id}: condition contradicted'
                    elif outcome is None:
                        reason = f'{gate_id}: required verified fact unavailable'
                    elif item.quality != 'VERIFIED' or item.source.upper() in {
                            'ACCESSIBILITY', 'SCREEN', 'SCREEN_ESTIMATED', 'MEDIA_PROJECTION', 'OCR', 'OCR_ESTIMATE',
                            'CSV_IMPORT', 'UNVERIFIED_IMPORT'}:
                        reason = f'{gate_id}: condition cannot be verified from unverified evidence'
                    elif outcome == 'NOT_APPLICABLE':
                        status, reason = 'NOT_APPLICABLE', 'Verified NORMAL classification; OTC-specific calibration does not apply'
                    elif outcome is True:
                        status, reason = 'PASS', f'{gate_id}: supplied verified evidence meets the condition'
                    else:
                        raise ValueError('unexpected outcome')
            except (ValueError, TypeError, KeyError, ArithmeticError, OverflowError):
                reason = f'{gate_id}: missing, malformed or unsupported facts/policy'
        gates.append({'id': gate_id, 'description': gate_id.replace('_', ' ').lower(), 'status': status,
                      'critical': True, 'severity': 'BLOCKING',
                      'applicable': 'NO' if status == 'NOT_APPLICABLE' else ('UNKNOWN' if status == 'UNKNOWN' else 'YES'),
                      'required_condition': REQUIREMENTS[gate_id], 'evidence': reason, 'reason': reason,
                      'evidence_source': source, 'timestamp': stamp, 'timestamp_kind': 'CLAIMED_UTC_SECONDS' if stamp is not None else None,
                      'source_frame_id': frame, 'source_candle_ref': candle_ref})
    return {'gates': gates, 'blocking_gates': dual_blocking_gates(gates), 'decision': 'WAIT',
            'scope': 'EVIDENCE_CHECK_ONLY', 'note': 'Evidence authenticity and signal authorization are not established.'}
