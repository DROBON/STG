"""Bounded, candle-only historical replay. Never produces actionable signals.

All inputs are unverified user-supplied data, not an authorized live feed.
Every submitted row gets an analysis, incomplete or invalid record; missing
expected timestamps are recorded without inventing OHLC. No future candle is
used for a decision at the current close.
"""
import csv
import datetime as dt
from decimal import Decimal, InvalidOperation, localcontext
import io
import itertools
import re
import secrets
import statistics
import threading

if __package__:
    from .critical_gates import historical_gates
else:
    from critical_gates import historical_gates

VERSION = 'candle-research-0.1'
PAIR = re.compile(r'^[A-Z]{3}/[A-Z]{3,4}$')
MAX_ROWS = 500
MAX_CYCLES = 2000
# Candidate claims only, never proof of platform availability or real-market identity.
PERSONAL_FOREX_CANDIDATES = frozenset(('EUR/USD', 'GBP/USD', 'USD/JPY', 'AUD/USD',
                                        'USD/CAD', 'USD/CHF', 'NZD/USD', 'EUR/JPY'))
PERSONAL_PERIODS = frozenset((60, 180, 300, 900, 1800, 3600, 14400))


def timestamp(value):
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError('invalid timestamp')
    try:
        parsed = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError('timezone required')
        return parsed.astimezone(dt.timezone.utc)
    except (ValueError, OverflowError) as exc:
        raise ValueError('invalid timezone-aware timestamp') from exc


def price(value):
    if isinstance(value, bool) or not isinstance(value, (str, int, float)) or len(str(value)) > 40:
        raise ValueError('invalid price')
    try:
        v = Decimal(str(value))
        if not v.is_finite() or v <= 0 or not -12 <= v.adjusted() <= 12 or v.as_tuple().exponent < -20 or len(v.as_tuple().digits) > 30:
            raise ValueError('price out of supported range/precision')
        return v
    except InvalidOperation as exc:
        raise ValueError('invalid price') from exc


def parse_row(row, period):
    if not isinstance(row, dict):
        raise ValueError('invalid row')
    stamp = timestamp(row.get('datetime'))
    if stamp.microsecond or stamp.timestamp() % period:
        raise ValueError('timestamp is not timeframe aligned')
    op, high, low, close = (price(row.get(k)) for k in ('open', 'high', 'low', 'close'))
    if high < max(op, low, close) or low > min(op, high, close):
        raise ValueError('invalid OHLC relationships')
    return {'t': stamp, 'o': op, 'h': high, 'l': low, 'c': close}


class ScreenCandleTracker:
    """Bounded single-stream tracker for *claimed* screen-estimated candle snapshots.

    Neither a client-supplied timestamp/scale ID nor repeated agreement verifies
    a chart, market, broker candle or closure. No images or signal state retained.
    A mismatch invalidates the active segment; recovery requires a later frame.
    """
    def __init__(self, asset, market_type, period, max_frame_age_seconds):
        if (not isinstance(asset, str) or not PAIR.fullmatch(asset) or market_type not in ('NORMAL', 'OTC') or
                (period is not None and (type(period) is not int or not 1 <= period <= 86400)) or type(max_frame_age_seconds) is not int or
                not 1 <= max_frame_age_seconds <= 30):
            raise ValueError('invalid tracker configuration')
        self.asset, self.market_type, self.period = asset, market_type, period
        self.max_frame_age = max_frame_age_seconds
        self.last_frame_id, self.last_frame_time = 0, None
        # Keep the accepted candle-start watermark across invalidation. A
        # fresh frame must not resurrect a previously superseded candle when
        # the current segment was cleared by a bad observation.
        self.last_candle_start = None
        self.current = None
        # Separate metadata-only geometry stream; never shares OHLC watermarks
        # with the one-frame estimate path or represents a candle identity.
        self.geometry = None
        self.visual_slots = []
        self.geometry_observations = []
        self.geometry_last_id = 0
        self.geometry_last_time = None
        self.epoch = 0
        self.stream_id = secrets.token_hex(16)
        self._lock = threading.Lock()

    def _invalidate(self, reason):
        self.current = None
        self.epoch += 1
        return {'status': 'INVALIDATED', 'reason': reason, 'classification': 'SCREEN_ESTIMATED', 'decision': 'WAIT'}

    def observe(self, frame, now):
        with self._lock:
            return self._observe_locked(frame, now)

    def _observe_locked(self, frame, now):
        if self.period is None:
            return self._invalidate('TIMEFRAME_UNKNOWN')
        keys = {'frame_id', 'observed_at', 'candle_start', 'asset', 'market_type', 'period_seconds', 'scale_id',
                'open', 'high', 'low', 'close', 'closure'}
        try:
            if not isinstance(frame, dict):
                return self._invalidate('MALFORMED_FRAME')
            frame_id = frame.get('frame_id')
            if type(frame_id) is not int or not 1 <= frame_id <= 2**53:
                return self._invalidate('INVALID_FRAME_ID')
            if frame_id <= self.last_frame_id:
                return self._invalidate('DUPLICATE_OR_OUT_OF_ORDER_FRAME')
            # Consume a valid new ID even when the schema, time or contents are rejected.
            self.last_frame_id = frame_id
            if set(frame) != keys:
                return self._invalidate('MALFORMED_FRAME')
            seen, current_time = timestamp(frame['observed_at']), timestamp(now)
            if self.last_frame_time is not None and seen <= self.last_frame_time:
                return self._invalidate('DUPLICATE_OR_OUT_OF_ORDER_FRAME')
            if not 0 <= (current_time - seen).total_seconds() <= self.max_frame_age:
                return self._invalidate('FRAME_STALE_OR_FUTURE')
            self.last_frame_time = seen
            if frame['asset'] != self.asset or frame['market_type'] != self.market_type:
                return self._invalidate('MARKET_CHANGED')
            if type(frame['period_seconds']) is not int or frame['period_seconds'] != self.period:
                return self._invalidate('TIMEFRAME_CHANGED_OR_UNKNOWN')
            scale = frame['scale_id']
            if not isinstance(scale, str) or re.fullmatch(r'[A-Za-z0-9_.:-]{1,80}', scale) is None:
                return self._invalidate('SCALE_UNKNOWN')
            if frame['closure'] not in ('FORMING', 'CLOSED_CLAIM', 'UNKNOWN'):
                return self._invalidate('INVALID_CLOSURE_STATE')
            bar = parse_row({'datetime': frame['candle_start'], **{k: frame[k] for k in ('open', 'high', 'low', 'close')}}, self.period)
            end = bar['t'] + dt.timedelta(seconds=self.period)
            if seen < bar['t'] or (frame['closure'] == 'FORMING' and seen >= end) or (frame['closure'] == 'CLOSED_CLAIM' and seen < end):
                return self._invalidate('CANDLE_TIME_OR_CLOSURE_CONFLICT')
            # A newly delivered frame can depict an arbitrarily old historical
            # chart. Fresh frame arrival alone must not revive an old bar claim.
            if seen >= end + dt.timedelta(seconds=self.period):
                return self._invalidate('CANDLE_OBSERVATION_TOO_OLD')
            if self.last_candle_start is not None and bar['t'] < self.last_candle_start:
                return self._invalidate('OUT_OF_ORDER_CANDLE')
            previous = self.current
            if previous is not None:
                if scale != previous['scale']:
                    return self._invalidate('SCALE_CHANGED_RECALIBRATION_REQUIRED')
                old = previous['bar']
                delta = (bar['t'] - old['t']).total_seconds()
                if delta < 0:
                    return self._invalidate('OUT_OF_ORDER_CANDLE')
                if delta > 0:
                    if delta != self.period:
                        return self._invalidate('MISSING_OR_OVERLAPPING_CANDLE')
                    if previous['closure'] != 'CLOSED_CLAIM_STABLE':
                        return self._invalidate('PREVIOUS_CLOSURE_UNCONFIRMED')
                    previous = None
                else:
                    if bar['o'] != old['o'] or bar['h'] < old['h'] or bar['l'] > old['l']:
                        return self._invalidate('INCONSISTENT_CANDLE_EVOLUTION')
                    if previous['closure'] in ('CLOSED_CLAIM_ONCE', 'CLOSED_CLAIM_STABLE') and (frame['closure'] != 'CLOSED_CLAIM' or bar != old):
                        return self._invalidate('CLOSED_CANDLE_CHANGED')
            if frame['closure'] == 'FORMING':
                closure = 'FORMING'
            elif frame['closure'] == 'UNKNOWN':
                closure = 'UNKNOWN'
            elif previous is not None and previous['closure'] in ('CLOSED_CLAIM_ONCE', 'CLOSED_CLAIM_STABLE'):
                closure = 'CLOSED_CLAIM_STABLE'
            else:
                closure = 'CLOSED_CLAIM_ONCE'
            identity = f'{self.stream_id}:{self.epoch}:{self.asset}:{self.market_type}:{self.period}:{bar["t"].isoformat()}'
            self.current = {'bar': bar, 'scale': scale, 'closure': closure, 'frame_id': frame_id,
                            'observed_at': seen, 'identity': identity}
            self.last_candle_start = bar['t']
            return {'status': 'TRACKING', 'decision': 'WAIT', 'classification': 'SCREEN_ESTIMATED',
                    'identity': identity, 'identity_status': 'UNVERIFIED_CLAIM', 'frame_id': frame_id,
                    'observed_at': seen.isoformat(), 'start_claim': bar['t'].isoformat(), 'period_seconds': self.period,
                    'market_type_claim': self.market_type, 'scale_id_claim': scale, 'closure': closure,
                    'ohlc': {name: str(bar[key]) for name, key in (('open','o'), ('high','h'), ('low','l'), ('close','c'))}}
        except (ValueError, TypeError, OverflowError, KeyError):
            return self._invalidate('MALFORMED_OR_INVALID_CANDLE')

    def reset_geometry(self):
        """Retire association while preserving its frame watermark."""
        with self._lock:
            self.geometry = None
            self.visual_slots = []
            self.geometry_observations = []

    def candidate_series(self):
        """Bounded snapshot of unverified visual slots, not ordered market candles."""
        with self._lock:
            if self.geometry is None or not self.visual_slots:
                return {'status':'UNKNOWN', 'reason':'NO_CURRENT_GEOMETRY_ASSOCIATION', 'decision':'BLOCK'}
            return {'status':'UNANCHORED', 'classification':'VISUAL_SLOT_CLAIMS',
                    'frame_id':self.geometry['frame_id'], 'segment_id':self.geometry['segment_id'],
                    'capture_generation':self.geometry['capture_generation'],
                    'candidate_count':len(self.visual_slots), 'observation_count':self.geometry['delivered_samples'],
                    'observations':list(self.geometry_observations),
                    'candidates':[{'ref':ref, 'visual_index':index, 'identity':'UNKNOWN',
                                   'timestamp':'UNKNOWN', 'closure':'UNKNOWN', 'eligibility':'BLOCK'}
                                  for index, ref in list(enumerate(self.visual_slots))[-8:]],
                    'candidates_truncated':len(self.visual_slots) > 8,
                    'ordering':'VISUAL_ONLY_UNVERIFIED', 'decision':'BLOCK'}

    def observe_geometry(self, frame, now):
        """Associate consecutive delivered geometry *claims*, never candle identities.

        The client reports an opaque segment and local sample counter, not the
        geometry itself. Schema/order checks cannot authenticate client claims or
        prove the frames depict the same candle. No pixels or prices are stored.
        """
        keys = {'frame_id', 'observed_at', 'asset', 'market_type', 'segment_id',
                'capture_generation', 'elapsed_ms', 'samples', 'candidates', 'chart_session'}
        def invalid(reason):
            self.geometry = None
            self.visual_slots = []
            self.geometry_observations = []
            return {'status':'INVALID', 'reason':reason}
        with self._lock:
            try:
                if not isinstance(frame, dict) or set(frame) != keys:
                    return invalid('MALFORMED_ASSOCIATION')
                frame_id = frame['frame_id']
                if type(frame_id) is not int or not 1 <= frame_id <= 2**53 or frame_id <= self.geometry_last_id:
                    return invalid('DUPLICATE_OR_OUT_OF_ORDER_FRAME')
                self.geometry_last_id = frame_id
                seen, current_time = timestamp(frame['observed_at']), timestamp(now)
                if self.geometry_last_time is not None and seen <= self.geometry_last_time:
                    return invalid('DUPLICATE_OR_OUT_OF_ORDER_TIME')
                if not 0 <= (current_time - seen).total_seconds() <= self.max_frame_age:
                    return invalid('FRAME_STALE_OR_FUTURE')
                self.geometry_last_time = seen
                if frame['asset'] != self.asset or frame['market_type'] != self.market_type:
                    return invalid('MARKET_CHANGED')
                segment = frame['segment_id']
                if (not isinstance(segment, str) or re.fullmatch(r'[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}', segment) is None or
                    type(frame['capture_generation']) is not int or not 0 <= frame['capture_generation'] <= 2**31 - 1 or
                    type(frame['elapsed_ms']) is not int or not 1 <= frame['elapsed_ms'] <= 2**53 or
                    type(frame['samples']) is not int or not 2 <= frame['samples'] <= min(frame_id, 1000000) or
                    type(frame['candidates']) is not int or not 2 <= frame['candidates'] <= 128 or
                    (frame['chart_session'] is not None and (not isinstance(frame['chart_session'], str) or
                     re.fullmatch(r'[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}', frame['chart_session']) is None))):
                    return invalid('MALFORMED_ASSOCIATION')
                previous = self.geometry
                count, reason = 1, 'FIRST_DELIVERED_FRAME'
                if previous is not None:
                    if frame['capture_generation'] != previous['capture_generation']:
                        return invalid('CAPTURE_GENERATION_CHANGED')
                    if frame['elapsed_ms'] <= previous['elapsed_ms']:
                        return invalid('ELAPSED_TIME_REPLAYED')
                    if segment != previous['segment_id'] or frame['chart_session'] != previous['chart_session']:
                        reason = 'SEGMENT_OR_CONTEXT_CHANGED'
                    elif (frame['samples'] != previous['samples'] + frame_id - previous['frame_id'] or
                          frame['candidates'] != previous['candidates']):
                        return invalid('INCONSISTENT_ASSOCIATION_CLAIM')
                    elif (frame_id != previous['frame_id'] + 1 or frame['elapsed_ms'] - previous['elapsed_ms'] > 5000 or
                          (seen - timestamp(previous['observed_at'])).total_seconds() > 5):
                        reason = 'DELIVERY_GAP'
                    else:
                        count, reason = min(previous['delivered_samples'] + 1, 1000000), 'CONSECUTIVE_CLIENT_CLAIMS'
                if reason != 'CONSECUTIVE_CLIENT_CLAIMS':
                    # A slot reference is an ephemeral visual association, not a
                    # candle ID. Never reuse it after a gap or context change.
                    self.visual_slots = [secrets.token_hex(16) for _ in range(frame['candidates'])]
                    self.geometry_observations = []
                self.geometry_observations.append({'frame_id':frame_id, 'observed_at':frame['observed_at']})
                self.geometry_observations = self.geometry_observations[-16:]
                self.geometry = {**frame, 'delivered_samples':count}
                return {'status':'UNANCHORED', 'reason':reason, 'frame_id':frame_id,
                        'segment_id':segment, 'capture_generation':frame['capture_generation'],
                        'delivered_samples':count, 'validation':'CLIENT_CLAIM',
                        'identity':'UNKNOWN', 'closure':'UNKNOWN', 'decision':'WAIT'}
            except (ValueError, TypeError, OverflowError, KeyError):
                return invalid('MALFORMED_ASSOCIATION')

    def observe_unanchored(self, frame, now):
        """Validate a single opted-in estimate with no asserted time/scale/identity.

        Only frame watermarks are retained; OHLC and gate evidence exist solely
        in the returned value. No continuity, candle identity, closure, timeframe
        or source trust is inferred, even across repeated observations.
        """
        if __package__:
            from .gate_evaluation import Evidence
        else:
            from gate_evaluation import Evidence
        with self._lock:
            if self.period is not None:
                return self._invalidate('UNANCHORED_MODE_REQUIRED'), None
            keys = {'frame_id', 'observed_at', 'asset', 'market_type', 'open', 'high', 'low', 'close'}
            try:
                if not isinstance(frame, dict):
                    return self._invalidate('MALFORMED_FRAME'), None
                frame_id = frame.get('frame_id')
                if type(frame_id) is not int or not 1 <= frame_id <= 2**53:
                    return self._invalidate('INVALID_FRAME_ID'), None
                if frame_id <= self.last_frame_id:
                    return self._invalidate('DUPLICATE_OR_OUT_OF_ORDER_FRAME'), None
                self.last_frame_id = frame_id
                if set(frame) != keys:
                    return self._invalidate('MALFORMED_FRAME'), None
                seen, current_time = timestamp(frame['observed_at']), timestamp(now)
                if self.last_frame_time is not None and seen <= self.last_frame_time:
                    return self._invalidate('DUPLICATE_OR_OUT_OF_ORDER_FRAME'), None
                if not 0 <= (current_time - seen).total_seconds() <= self.max_frame_age:
                    return self._invalidate('FRAME_STALE_OR_FUTURE'), None
                self.last_frame_time = seen
                if frame['asset'] != self.asset or frame['market_type'] != self.market_type:
                    return self._invalidate('MARKET_CHANGED'), None
                values = {key: price(frame[key]) for key in ('open', 'high', 'low', 'close')}
                if values['high'] < max(values.values()) or values['low'] > min(values.values()):
                    return self._invalidate('INVALID_OHLC'), None
                # No retained current bar or stable identity can be established here.
                self.current = None
                evidence = Evidence({**{k:str(v) for k,v in values.items()}, 'closure':'UNKNOWN',
                                     'classification':'SCREEN_ESTIMATED'}, seen.timestamp(),
                                    'UNVERIFIED', 'SCREEN_ESTIMATED', frame_id)
                return {'status':'UNANCHORED', 'decision':'WAIT', 'classification':'SCREEN_ESTIMATED',
                        'frame_id':frame_id, 'timeframe':'UNKNOWN', 'closure':'UNKNOWN',
                        'identity':'UNKNOWN'}, evidence
            except (ValueError, TypeError, OverflowError, KeyError, ArithmeticError):
                return self._invalidate('MALFORMED_OR_INVALID_CANDLE'), None

    def candle_gate_evidence(self):
        """Return only UNVERIFIED gate evidence; a stable claim is not verified closure."""
        if __package__:
            from .gate_evaluation import Evidence
        else:
            from gate_evaluation import Evidence
        with self._lock:
            if self.current is None:
                return None
            c = self.current
            values = {name: str(c['bar'][key]) for name, key in (('open','o'), ('high','h'), ('low','l'), ('close','c'))}
            values['closure'] = 'UNKNOWN'
            values['classification'] = 'SCREEN_ESTIMATED'
            return Evidence(values, c['observed_at'].timestamp(), 'UNVERIFIED', 'SCREEN_ESTIMATED',
                            c['frame_id'], c['identity'])


def ratio(a, b):
    return str(a / b) if b else None


def micro(candle, previous):
    o, h, l, c = (candle[k] for k in ('o', 'h', 'l', 'c'))
    rng, body = h - l, abs(c - o)
    upper, lower = h - max(o, c), min(o, c) - l
    ranges = [x['h'] - x['l'] for x in previous[-20:]]
    bodies = [abs(x['c'] - x['o']) for x in previous[-20:]]
    median_range = statistics.median(ranges) if ranges else None
    median_body = statistics.median(bodies) if bodies else None
    wick_ranges = [max(x['h'] - max(x['o'], x['c']), min(x['o'], x['c']) - x['l']) for x in previous[-20:]]
    median_wick = statistics.median(wick_ranges) if wick_ranges else None
    prior_range = ranges[-1] if ranges else None
    prior_body = bodies[-1] if bodies else None
    return {'open': str(o), 'high': str(h), 'low': str(l), 'close': str(c),
            'direction': 'BULLISH' if c > o else 'BEARISH' if c < o else 'NEUTRAL',
            'range': str(rng), 'body': str(body), 'upper_wick': str(upper), 'lower_wick': str(lower),
            'body_range_ratio': ratio(body, rng), 'upper_range_ratio': ratio(upper, rng),
            'lower_range_ratio': ratio(lower, rng), 'upper_body_ratio': ratio(upper, body),
            'lower_body_ratio': ratio(lower, body), 'close_location': ratio(c-l, rng),
            'open_location': ratio(o-l, rng),
            'relative_range_to_prior_median': ratio(rng, median_range) if median_range is not None else None,
            'relative_body_to_prior_median': ratio(body, median_body) if median_body is not None else None,
            'range_percentile_prior': str(sum(r <= rng for r in ranges) / len(ranges)) if ranges else None,
            'body_percentile_prior': str(sum(b <= body for b in bodies) / len(bodies)) if bodies else None,
            'range_change_from_prior': str(rng - prior_range) if prior_range is not None else None,
            'body_change_from_prior': str(body - prior_body) if prior_body is not None else None,
            'lower_rejection_ratio': ratio(lower, rng), 'upper_rejection_ratio': ratio(upper, rng),
            'abnormal_range': (rng > 4 * median_range) if len(ranges) >= 10 and median_range else None,
            'abnormal_wick': (max(upper, lower) > 4 * median_wick) if len(wick_ranges) >= 10 and median_wick else None,
            'wick_imbalance': str(lower-upper)}


def patterns(current, previous):
    o, h, l, c = (current[k] for k in ('o', 'h', 'l', 'c'))
    rng, body = h-l, abs(c-o)
    upper, lower = h-max(o,c), min(o,c)-l
    found = []
    def add(name, rule):
        found.append({'name': name, 'rule': rule, 'confirmation': 'UNCONFIRMED', 'directional_signal': False})
    if rng:
        if body <= rng * Decimal('.1'):
            add('DOJI', 'body <= 10% of range')
            if lower >= rng * Decimal('.6') and upper <= rng * Decimal('.1'): add('DRAGONFLY_DOJI', 'long lower wick, small upper wick')
            if upper >= rng * Decimal('.6') and lower <= rng * Decimal('.1'): add('GRAVESTONE_DOJI', 'long upper wick, small lower wick')
            if upper >= rng * Decimal('.3') and lower >= rng * Decimal('.3'): add('LONG_LEGGED_DOJI', 'both wicks >= 30% of range')
        if body <= rng * Decimal('.35') and lower >= rng * Decimal('.6') and upper <= rng * Decimal('.2'):
            add('HAMMER_OR_BULLISH_PIN_SHAPE', 'lower wick >= 60%, upper wick <= 20%, body <= 35%; context required')
        if body <= rng * Decimal('.35') and upper >= rng * Decimal('.6') and lower <= rng * Decimal('.2'):
            add('SHOOTING_STAR_OR_BEARISH_PIN_SHAPE', 'upper wick >= 60%, lower wick <= 20%, body <= 35%; context required')
        if body >= rng * Decimal('.9'):
            add('BULLISH_MARUBOZU' if c > o else 'BEARISH_MARUBOZU', 'body >= 90% of range')
        if body <= rng * Decimal('.3') and upper >= rng * Decimal('.2') and lower >= rng * Decimal('.2'):
            add('SPINNING_TOP', 'small body with wicks on both sides')
    if previous:
        p = previous[-1]
        if p['c'] < p['o'] and c > o and o <= p['c'] and c >= p['o'] and (o < p['c'] or c > p['o']):
            add('BULLISH_ENGULFING', 'bullish body strictly extends prior bearish body')
        if p['c'] > p['o'] and c < o and o >= p['c'] and c <= p['o'] and (o > p['c'] or c < p['o']):
            add('BEARISH_ENGULFING', 'bearish body strictly extends prior bullish body')
        if max(o,c) < max(p['o'],p['c']) and min(o,c) > min(p['o'],p['c']):
            add('HARAMI_BODY', 'current body strictly inside previous body; confirmation required')
            if p['c'] < p['o'] and c > o:
                add('BULLISH_HARAMI_SHAPE', 'bullish body strictly inside preceding bearish body')
            if p['c'] > p['o'] and c < o:
                add('BEARISH_HARAMI_SHAPE', 'bearish body strictly inside preceding bullish body')
        if h < p['h'] and l > p['l']: add('INSIDE_BAR', 'entire range strictly within prior range')
        if h > p['h'] and l < p['l']: add('OUTSIDE_BAR', 'entire range strictly exceeds prior range')
        midpoint = (p['o'] + p['c']) / 2
        if p['c'] < p['o'] and c > o and o < p['l'] and midpoint < c < p['o']:
            add('PIERCING_LINE', 'gap below previous low, bullish close above prior body midpoint but below prior open')
        if p['c'] > p['o'] and c < o and o > p['h'] and p['o'] < c < midpoint:
            add('DARK_CLOUD_COVER', 'gap above previous high, bearish close below prior body midpoint but above prior open')
        if p['c'] < p['o'] and c > o and l == p['l']:
            add('TWEEZER_BOTTOM_EXACT', 'opposing candles with exactly equal lows')
        if p['c'] > p['o'] and c < o and h == p['h']:
            add('TWEEZER_TOP_EXACT', 'opposing candles with exactly equal highs')
        if p['c'] < p['o'] and c > o and c == p['c']:
            add('BULLISH_COUNTERATTACK_EXACT', 'opposing body closes exactly match')
        if p['c'] > p['o'] and c < o and c == p['c']:
            add('BEARISH_COUNTERATTACK_EXACT', 'opposing body closes exactly match')
        if rng and p['c'] < p['o'] and c > o and l > p['h'] and body >= rng * Decimal('.5'):
            add('BULLISH_KICKER_SHAPE', 'bullish strong body and full gap above previous bearish range')
        if rng and p['c'] > p['o'] and c < o and h < p['l'] and body >= rng * Decimal('.5'):
            add('BEARISH_KICKER_SHAPE', 'bearish strong body and full gap below previous bullish range')
    if len(previous) >= 2:
        a, b = previous[-2:]
        if all(x['c'] > x['o'] for x in (a,b,current)) and a['c'] < b['c'] < c:
            add('THREE_RISING_BULLISH_CANDLES', 'three bullish candles with rising closes; not Three Soldiers confirmation')
        if all(x['c'] < x['o'] for x in (a,b,current)) and a['c'] > b['c'] > c:
            add('THREE_FALLING_BEARISH_CANDLES', 'three bearish candles with falling closes; not Three Crows confirmation')
        middle_range = b['h'] - b['l']
        small_middle = middle_range > 0 and abs(b['c'] - b['o']) <= middle_range * Decimal('.3')
        middle_doji = middle_range > 0 and abs(b['c'] - b['o']) <= middle_range * Decimal('.1')
        if a['c'] < a['o'] and small_middle and b['c'] < a['c'] and c > o and c > (a['o']+a['c'])/2:
            add('MORNING_STAR_SHAPE', 'bearish first, small lower middle, bullish third closes beyond first body midpoint')
            if middle_doji: add('MORNING_DOJI_STAR_SHAPE', 'morning star shape with middle body <= 10% of its range')
        if a['c'] > a['o'] and small_middle and b['c'] > a['c'] and c < o and c < (a['o']+a['c'])/2:
            add('EVENING_STAR_SHAPE', 'bullish first, small higher middle, bearish third closes below first body midpoint')
            if middle_doji: add('EVENING_DOJI_STAR_SHAPE', 'evening star shape with middle body <= 10% of its range')
        inside = max(b['o'], b['c']) < max(a['o'], a['c']) and min(b['o'], b['c']) > min(a['o'], a['c'])
        if inside and a['c'] < a['o'] and b['c'] > b['o'] and c > o and c > a['o']:
            add('THREE_INSIDE_UP_SHAPE', 'bullish harami followed by bullish close above first open')
        if inside and a['c'] > a['o'] and b['c'] < b['o'] and c < o and c < a['o']:
            add('THREE_INSIDE_DOWN_SHAPE', 'bearish harami followed by bearish close below first open')
        if a['c'] < a['o'] and b['c'] > b['o'] and b['o'] <= a['c'] and b['c'] >= a['o'] and (b['o'] < a['c'] or b['c'] > a['o']) and c > o and c > b['c']:
            add('THREE_OUTSIDE_UP_SHAPE', 'bullish engulfing followed by bullish higher close')
        if a['c'] > a['o'] and b['c'] < b['o'] and b['o'] >= a['c'] and b['c'] <= a['o'] and (b['o'] > a['c'] or b['c'] < a['o']) and c < o and c < b['c']:
            add('THREE_OUTSIDE_DOWN_SHAPE', 'bearish engulfing followed by bearish lower close')
        ranges = [x['h'] - x['l'] for x in (a,b,current)]
        strong = all(r > 0 and abs(x['c']-x['o']) >= r * Decimal('.5') for x,r in zip((a,b,current), ranges))
        if strong and all(x['c'] > x['o'] for x in (a,b,current)) and a['c'] < b['c'] < c and a['o'] < b['o'] < a['c'] and b['o'] < o < b['c']:
            add('THREE_WHITE_SOLDIERS_SHAPE', 'three strong bullish bodies with rising closes and opens inside previous body')
        if strong and all(x['c'] < x['o'] for x in (a,b,current)) and a['c'] > b['c'] > c and a['c'] < b['o'] < a['o'] and b['c'] < o < b['o']:
            add('THREE_BLACK_CROWS_SHAPE', 'three strong bearish bodies with falling closes and opens inside previous body')
    if len(previous) >= 4:
        first, *middle = previous[-4:]
        inside = all(x['h'] <= first['h'] and x['l'] >= first['l'] for x in middle)
        if inside and first['c'] > first['o'] and all(x['c'] < x['o'] for x in middle) and c > o and c > first['h']:
            add('RISING_THREE_METHODS_SHAPE', 'bullish first, three bearish bars inside first range, bullish close above first high')
        if inside and first['c'] < first['o'] and all(x['c'] > x['o'] for x in middle) and c < o and c < first['l']:
            add('FALLING_THREE_METHODS_SHAPE', 'bearish first, three bullish bars inside first range, bearish close below first low')
    return found


def pattern_followup(previous, current, previous_patterns):
    """Describe next-bar crossings of a prior shape's range; never verify or signal.

    The rule uses only the immediately previous and current candle. It does not
    revise the previous record, predict outcomes, or treat unverified imported
    closure as broker-confirmed. Direction-neutral/ambiguous shapes are omitted.
    """
    sides = {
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
    crossed = 'UP' if current['c'] > previous['h'] else 'DOWN' if current['c'] < previous['l'] else None
    observations = []
    for item in previous_patterns:
        side = sides.get(item['name'])
        if side is None:
            continue
        state = ('UNRESOLVED' if crossed is None else
                 'FOLLOW_THROUGH_SHAPE' if crossed == side else 'OPPOSING_CROSS_SHAPE')
        observations.append({'pattern':item['name'], 'state':state, 'classification':'UNVERIFIED_HEURISTIC',
                             'source_candle':previous['t'].isoformat(), 'observed_at':current['t'].isoformat(),
                             'rule':'next close strictly above prior high or below prior low',
                             'directional_signal':False})
    return observations


def sequence(candles):
    out = {}
    for n in (2, 3, 5, 10, 20, 30):
        if len(candles) < n:
            out[str(n)] = {'status': 'INSUFFICIENT'}; continue
        window = candles[-n:]
        directions = [1 if x['c'] > x['o'] else -1 if x['c'] < x['o'] else 0 for x in window]
        out[str(n)] = {'status': 'AVAILABLE', 'bullish': directions.count(1), 'bearish': directions.count(-1),
                       'neutral': directions.count(0), 'alternations': sum(a*b == -1 for a,b in zip(directions,directions[1:])),
                       'net_close_change': str(window[-1]['c'] - window[0]['c']),
                       'total_range': str(max(x['h'] for x in window)-min(x['l'] for x in window))}
    return out


def structure_context(history, swings):
    """Only already-confirmed pivots; descriptive heuristics, not trading rules."""
    highs = [s for s in swings if s['kind'] == 'SWING_HIGH']
    lows = [s for s in swings if s['kind'] == 'SWING_LOW']
    structure = 'INSUFFICIENT'
    if len(highs) >= 2 and len(lows) >= 2:
        hh = Decimal(highs[-1]['price']) > Decimal(highs[-2]['price'])
        hl = Decimal(lows[-1]['price']) > Decimal(lows[-2]['price'])
        lh = Decimal(highs[-1]['price']) < Decimal(highs[-2]['price'])
        ll = Decimal(lows[-1]['price']) < Decimal(lows[-2]['price'])
        structure = 'UP_STRUCTURE' if hh and hl else 'DOWN_STRUCTURE' if lh and ll else 'TRANSITION_OR_RANGE'
    breakout = []
    if len(history) >= 2:
        prev, now = history[-2:]
        if highs:
            level = Decimal(highs[-1]['price'])
            if prev['c'] <= level and now['c'] > level: breakout.append('CLOSE_ABOVE_CONFIRMED_HIGH')
            elif now['h'] > level and now['c'] <= level: breakout.append('WICK_ABOVE_HIGH_WITHOUT_CLOSE')
        if lows:
            level = Decimal(lows[-1]['price'])
            if prev['c'] >= level and now['c'] < level: breakout.append('CLOSE_BELOW_CONFIRMED_LOW')
            elif now['l'] < level and now['c'] >= level: breakout.append('WICK_BELOW_LOW_WITHOUT_CLOSE')
    regime = 'INSUFFICIENT'
    if len(history) >= 10:
        w = history[-10:]
        ds = [1 if c['c'] > c['o'] else -1 if c['c'] < c['o'] else 0 for c in w]
        total = sum(c['h'] - c['l'] for c in w)
        displacement = (w[-1]['c'] - w[0]['c']) / total if total else Decimal(0)
        changes = sum(a*b == -1 for a,b in zip(ds,ds[1:]))
        regime = ('DIRECTIONAL_UP' if displacement > Decimal('.35') and ds.count(1) >= 6 else
                  'DIRECTIONAL_DOWN' if displacement < Decimal('-.35') and ds.count(-1) >= 6 else
                  'CHOPPY' if changes >= 6 else 'SIDEWAYS_OR_MIXED')
    return {'structure':structure, 'regime':regime, 'breakout_observations':breakout,
            'latest_confirmed_high':highs[-1] if highs else None,
            'latest_confirmed_low':lows[-1] if lows else None,
            'note':'Heuristic descriptions, not verified zones, BOS/CHoCH, or signals.'}


def causal_price_context(history, prior_swings):
    """Descriptive observations from bars through now and pivots confirmed before now.

    Clusters use a prior-range tolerance, not a calibrated support/resistance model.
    Crossings are observations, never confirmed trading signals.
    """
    result = {'status': 'INSUFFICIENT', 'structure_before': 'INSUFFICIENT', 'events': [], 'zones': [],
              'range_regime': 'UNKNOWN', 'note': 'Unverified import; heuristic zones and crossings, not signals.'}
    if len(history) < 2:
        return result
    previous, current = history[-2:]
    structure = structure_context(history[:-1], prior_swings)['structure']
    result['structure_before'] = structure
    highs = [s for s in prior_swings if s['kind'] == 'SWING_HIGH']
    lows = [s for s in prior_swings if s['kind'] == 'SWING_LOW']
    for items, side in ((highs, 'HIGH'), (lows, 'LOW')):
        if not items:
            continue
        level = Decimal(items[-1]['price'])
        crossed = previous['c'] <= level < current['c'] if side == 'HIGH' else previous['c'] >= level > current['c']
        failed = previous['c'] > level >= current['c'] if side == 'HIGH' else previous['c'] < level <= current['c']
        if crossed:
            aligned = (side == 'HIGH' and structure == 'UP_STRUCTURE') or (side == 'LOW' and structure == 'DOWN_STRUCTURE')
            opposing = (side == 'HIGH' and structure == 'DOWN_STRUCTURE') or (side == 'LOW' and structure == 'UP_STRUCTURE')
            label = 'BOS_SHAPE' if aligned else 'CHOCH_SHAPE' if opposing else 'CLOSE_CROSS_SHAPE'
            result['events'].append({'kind': label, 'side': side, 'level': str(level), 'confirmation': 'UNCONFIRMED'})
        elif failed:
            result['events'].append({'kind': 'FAILED_BREAK_SHAPE', 'side': side, 'level': str(level), 'confirmation': 'UNCONFIRMED'})
        elif (side == 'HIGH' and current['h'] > level >= current['c']) or (side == 'LOW' and current['l'] < level <= current['c']):
            result['events'].append({'kind': 'WICK_REJECTION_SHAPE', 'side': side, 'level': str(level), 'confirmation': 'UNCONFIRMED'})
    prior_ranges = [x['h'] - x['l'] for x in history[-21:-1]]
    tolerance = statistics.median(prior_ranges) * Decimal('.25') if prior_ranges else Decimal(0)
    if tolerance > 0:
        for kind, pivots in (('RESISTANCE', highs[-24:]), ('SUPPORT', lows[-24:])):
            groups = []
            for p in sorted(Decimal(s['price']) for s in pivots):
                if groups and p - groups[-1][0] <= tolerance:
                    groups[-1].append(p)
                else:
                    groups.append([p])
            for group in groups:
                lo, hi = min(group), max(group)
                touched = current['l'] <= hi and current['h'] >= lo
                # These are causal relations to a zone constructed from prior
                # confirmed pivots. They are not proof of support or resistance.
                relation = ('CLOSE_CROSSED_ABOVE' if previous['c'] <= hi and current['c'] > hi else
                            'CLOSE_CROSSED_BELOW' if previous['c'] >= lo and current['c'] < lo else
                            'RETEST_FROM_ABOVE_SHAPE' if previous['c'] > hi and touched and current['c'] > hi else
                            'RETEST_FROM_BELOW_SHAPE' if previous['c'] < lo and touched and current['c'] < lo else
                            'RANGE_TOUCH' if touched else 'NO_CONTACT')
                result['zones'].append({'kind': kind, 'lower': str(lo), 'upper': str(hi), 'pivot_count': len(group),
                                        'current_range_intersects': touched, 'distance_from_close': str(current['c'] - (lo + hi) / 2),
                                        'current_relation':relation, 'confirmation':'UNVERIFIED',
                                        'status': 'UNVERIFIED_HEURISTIC'})
        result['zones'] = result['zones'][-24:]
    if len(history) >= 13:
        earlier = statistics.median(x['h'] - x['l'] for x in history[-13:-3])
        recent = statistics.median(x['h'] - x['l'] for x in history[-3:])
        if earlier > 0:
            result['range_regime'] = 'COMPRESSION' if recent < earlier * Decimal('.5') else 'EXPANSION' if recent > earlier * Decimal('1.5') else 'MIXED'
    if highs or lows:
        result['status'] = 'AVAILABLE_UNVERIFIED'
    return result


def chart_pattern_shapes(history, prior_swings):
    """Past-only geometric hypotheses, never confirmation or a trade signal.

    Pivots must already have been confirmed before the current bar. Fixed
    tolerance/window thresholds are descriptive, not tuned or calibrated.
    The history is the current contiguous sequence, reset on gaps/invalid bars.
    """
    result = []
    if len(history) < 2:
        return result
    ranges = [x['h'] - x['l'] for x in history[-21:-1]]
    tolerance = statistics.median(ranges) * Decimal('.25') if ranges else Decimal(0)
    prior_index = {x['t'].isoformat(): i for i, x in enumerate(history[-61:-1])}
    pivots = [s for s in prior_swings if s['pivot_at'] in prior_index and s['confirmed_at'] in prior_index and
              prior_index[s['confirmed_at']] - prior_index[s['pivot_at']] >= 2][-5:]

    def add(name, selected, neckline=None):
        item = {'name': name, 'confirmation': 'UNCONFIRMED', 'directional_signal': False,
                'classification': 'UNVERIFIED_HISTORICAL_SHAPE',
                'rule': 'heuristic only; context and independent confirmation required'}
        if selected:
            item['pivot_times'] = [s['pivot_at'] for s in selected]
            item['pivot_confirmed_at'] = [s['confirmed_at'] for s in selected]
            item['neckline_claim'] = str(neckline)
        result.append(item)

    # Do not construct a pattern from two pivot types on the same candle.
    if tolerance > 0 and len(pivots) >= 3:
        p = pivots[-3:]
        kinds = [s['kind'] for s in p]
        vals = [Decimal(s['price']) for s in p]
        distinct = len({s['pivot_at'] for s in p}) == 3
        near = abs(vals[0] - vals[2]) <= tolerance
        if distinct and near and kinds == ['SWING_HIGH','SWING_LOW','SWING_HIGH'] and vals[1] < min(vals[0], vals[2]) - tolerance:
            add('DOUBLE_TOP_SHAPE', p, vals[1])
        if distinct and near and kinds == ['SWING_LOW','SWING_HIGH','SWING_LOW'] and vals[1] > max(vals[0], vals[2]) + tolerance:
            add('DOUBLE_BOTTOM_SHAPE', p, vals[1])
    if tolerance > 0 and len(pivots) == 5 and len({s['pivot_at'] for s in pivots}) == 5:
        kinds = [s['kind'] for s in pivots]
        a, b, c, d, e = [Decimal(s['price']) for s in pivots]
        if (kinds == ['SWING_HIGH','SWING_LOW','SWING_HIGH','SWING_LOW','SWING_HIGH'] and
                abs(a-e) <= tolerance and c > max(a,e) + tolerance and max(b,d) < min(a,e)):
            add('HEAD_AND_SHOULDERS_TOP_SHAPE', pivots, (b+d)/2)
        if (kinds == ['SWING_LOW','SWING_HIGH','SWING_LOW','SWING_HIGH','SWING_LOW'] and
                abs(a-e) <= tolerance and c < min(a,e) - tolerance and min(b,d) > max(a,e)):
            add('INVERSE_HEAD_AND_SHOULDERS_SHAPE', pivots, (b+d)/2)
    # Four-bar directional pole followed by five bars of smaller consolidation.
    # The current closed import bar belongs to consolidation, not a forecast.
    if len(history) >= 9:
        pole, consolidation = history[-9:-5], history[-5:]
        displacement = pole[-1]['c'] - pole[0]['o']
        baseline = statistics.median(x['h'] - x['l'] for x in pole)
        width = max(x['h'] for x in consolidation) - min(x['l'] for x in consolidation)
        if baseline > 0 and abs(displacement) >= baseline * 2 and 0 < width <= abs(displacement):
            highs, lows = [x['h'] for x in consolidation], [x['l'] for x in consolidation]
            contraction = highs[-1] < highs[0] and lows[-1] > lows[0]
            counter = ((displacement > 0 and highs[-1] < highs[0] and lows[-1] < lows[0]) or
                       (displacement < 0 and highs[-1] > highs[0] and lows[-1] > lows[0]))
            if contraction:
                add('PENNANT_CONSOLIDATION_SHAPE', None)
            elif counter:
                add('FLAG_CONSOLIDATION_SHAPE', None)
    return result


def analyze_csv(csv_text, asset, market_type, period, as_of=None, *, account_context=None):
    with localcontext() as context:
        context.prec = 60
        return _analyze_csv(csv_text, asset, market_type, period, as_of, account_context=account_context)


def _analyze_csv(csv_text, asset, market_type, period, as_of=None, *, allow_otc_research=False, account_context=None):
    if account_context is not None and (account_context not in ('DEMO', 'REAL') or market_type != 'NORMAL' or
                                        not isinstance(asset, str) or asset not in PERSONAL_FOREX_CANDIDATES or
                                        type(period) is not int or period not in PERSONAL_PERIODS):
        raise ValueError('unsupported personal account, market, candidate or timeframe')
    if market_type == 'OTC' and not allow_otc_research:
        raise ValueError('OTC_MARKET_BLOCKED')  # Legacy API remains fail-closed.
    if market_type not in (('NORMAL', 'OTC') if allow_otc_research else ('NORMAL',)) or not isinstance(asset, str) or not PAIR.fullmatch(asset):
        raise ValueError('MARKET_NOT_VERIFIED')
    if isinstance(period, bool) or not isinstance(period, int) or not 1 <= period <= 86400:
        raise ValueError('invalid timeframe')
    if not isinstance(csv_text, str) or len(csv_text.encode('utf-8')) > 100000:
        raise ValueError('CSV too large')
    cutoff = timestamp(as_of) if as_of is not None else dt.datetime.now(dt.timezone.utc)
    reader = csv.DictReader(io.StringIO(csv_text, newline=''))
    required = {'datetime','open','high','low','close'}
    if not reader.fieldnames or len(reader.fieldnames) != len(set(reader.fieldnames)) or not required <= set(reader.fieldnames):
        raise ValueError('CSV requires unique datetime,open,high,low,close columns')
    rows = list(itertools.islice(reader, MAX_ROWS + 1))
    if not rows or len(rows) > MAX_ROWS:
        raise ValueError('CSV must contain 1 to 500 rows')
    if account_context is not None:
        # Check all declared identity fields before doing any personal-account
        # calculations. A mixed import must not become a partially valid replay.
        # Absence or falsification of these fields is not source verification.
        identity = {'asset': asset, 'market_type': market_type,
                    'timeframe_seconds': str(period), 'account_context': account_context}
        for row in rows:
            if None in row or any(key in row and row[key] != value for key, value in identity.items()):
                raise ValueError('CSV contains conflicting or malformed account/market identity')
    records, history, swings = [], [], []
    last = None
    sequence_compromised = False
    for index, row in enumerate(rows, 2):
        t = None
        try:
            t = timestamp(row.get('datetime'))
            if t.microsecond or t.timestamp() % period:
                raise ValueError('timestamp is not timeframe aligned')
            if last and t <= last:
                raise ValueError('duplicate or out-of-order timestamp')
            if last:
                missing = int((t - last).total_seconds() // period) - 1
                if len(records) + missing + 1 > MAX_CYCLES:
                    raise ValueError('too many expected cycles; narrow the requested range')
                if missing:
                    sequence_compromised = True
                    for j in range(1, missing + 1):
                        expected = last + dt.timedelta(seconds=period*j)
                        closed = expected + dt.timedelta(seconds=period) <= cutoff
                        records.append({'timestamp': expected.isoformat(),
                                        'cycle': 'MISSED' if closed else 'INCOMPLETE', 'decision': 'BLOCK',
                                        'reason': 'MISSING_CANDLE' if closed else 'CANDLE_NOT_CLOSED_NO_DATA'})
                    history, swings = [], []
            elif len(records) + 1 > MAX_CYCLES:
                raise ValueError('too many expected cycles; narrow the requested range')
            last = t
            if None in row:
                raise ValueError('extra CSV columns')
            if ('asset' in row and row['asset'] != asset) or ('market_type' in row and row['market_type'] != market_type):
                raise ValueError('row market identity mismatch')
            if 'timeframe_seconds' in row and row['timeframe_seconds'] != str(period):
                raise ValueError('row timeframe mismatch')
            if account_context is not None and 'account_context' in row and row['account_context'] != account_context:
                raise ValueError('row account context mismatch')
            candle = parse_row(row, period)
            if t + dt.timedelta(seconds=period) > cutoff:
                records.append({'row': index, 'timestamp': t.isoformat(), 'cycle': 'INCOMPLETE',
                                'decision': 'BLOCK', 'reason': 'CANDLE_NOT_CLOSED'})
                history, swings = [], []
                continue
            details = micro(candle, history)
            detected = patterns(candle, history)
            followup = pattern_followup(history[-1], candle, patterns(history[-1], history[:-1])) if history else []
            prior_swings = list(swings)
            history.append(candle)
            if len(history) >= 5:
                five = history[-5:]; pivot = five[2]
                for key, kind, pred in (('h', 'SWING_HIGH', lambda a,b:a>b), ('l', 'SWING_LOW', lambda a,b:a<b)):
                    if all(pred(pivot[key], x[key]) for x in (five[0],five[1],five[3],five[4])):
                        swings.append({'kind':kind, 'price':str(pivot[key]), 'pivot_at':pivot['t'].isoformat(),
                                       'confirmed_at':t.isoformat(), 'confirmation_delay_bars':2})
            records.append({'row': index, 'timestamp': t.isoformat(), 'cycle': 'ANALYZED', 'decision': 'BLOCK',
                            'reason': 'MARKET_NOT_VERIFIED', 'microstructure': details, 'patterns': detected,
                            'pattern_followup': followup, 'sequence': sequence(history), 'confirmed_swings': swings[-6:],
                            'context': structure_context(history, swings),
                            'causal_context': causal_price_context(history, prior_swings),
                            'chart_pattern_shapes': chart_pattern_shapes(history, prior_swings),
                            'critical_gate_inventory': historical_gates(sequence_compromised=sequence_compromised),
                            'gates': [{'id':'MARKET_IDENTITY', 'status':'UNKNOWN', 'critical':True},
                                      {'id':'SOURCE_AND_COMPATIBILITY', 'status':'UNKNOWN', 'critical':True},
                                      {'id':'LIVE_FRESHNESS', 'status':'UNKNOWN', 'critical':True},
                                      {'id':'OTC_EXCLUSION', 'status':'UNKNOWN', 'critical':True},
                                      {'id':'CANDLE_OHLC', 'status':'PASS', 'critical':True},
                                      {'id':'SEQUENCE_INTEGRITY', 'status':'FAIL' if sequence_compromised else 'PASS', 'critical':True},
                                      {'id':'ABNORMAL_RANGE', 'status':'UNKNOWN' if details['abnormal_range'] is None else ('FAIL' if details['abnormal_range'] else 'PASS'), 'critical':True}]})
        except (ValueError, TypeError, OverflowError) as exc:
            if str(exc).startswith('too many expected cycles'):
                raise
            records.append({'row': index, 'timestamp': t.isoformat() if t is not None else None,
                            'cycle':'INVALID', 'decision':'BLOCK', 'reason':str(exc)})
            sequence_compromised = True
            history, swings = [], []
    counts = {kind: sum(x['cycle'] == kind for x in records) for kind in ('ANALYZED','MISSED','INCOMPLETE','INVALID')}
    return {'engine_version': VERSION, 'source_status':'UNVERIFIED_IMPORT', 'asset_claim':asset,
            'market_type_claim':market_type, 'timeframe_seconds':period, 'as_of_utc':cutoff.isoformat(),
            'signal':'BLOCK', 'reason':'MARKET_NOT_VERIFIED', 'submitted_rows':len(rows),
            'counts':counts, 'cycles':records,
            'limitations':'Historical user input is not verified live, broker-compatible, a trading signal, or proof of profitability.'}
