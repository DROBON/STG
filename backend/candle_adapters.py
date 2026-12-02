"""Typed, fail-closed candle adapter boundary. No trusted issuer is configured.

VALIDATED means schema/sequence validation only. It does not authenticate the
provider, license, account, broker, candle closure or live-feed freshness.
Adapters cannot grant trust by returning booleans or self-declared status.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
import csv
import hashlib
import io
import json

if __package__:
    from .candle_intelligence import PERSONAL_FOREX_CANDIDATES, PERSONAL_PERIODS, parse_row, timestamp, price
else:
    from candle_intelligence import PERSONAL_FOREX_CANDIDATES, PERSONAL_PERIODS, parse_row, timestamp, price

MAX_BYTES = 100000
MAX_ROWS = 500
REQUIRED = frozenset(('datetime', 'open', 'high', 'low', 'close'))
OPTIONAL = frozenset(('asset', 'market_type', 'timeframe_seconds', 'account_context'))


class EvidenceState(str, Enum):
    UNVERIFIED = 'UNVERIFIED'
    VALIDATED = 'VALIDATED'
    CLOSED = 'CLOSED'
    ELIGIBLE = 'ELIGIBLE'
    REJECTED = 'REJECTED'
    STALE = 'STALE'
    BLOCKED = 'BLOCKED'


@dataclass(frozen=True)
class MarketScope:
    asset: str
    market_type: str
    period_seconds: int
    account_context: str

    def __post_init__(self):
        if (not isinstance(self.asset, str) or self.asset not in PERSONAL_FOREX_CANDIDATES or self.market_type != 'NORMAL' or
                type(self.period_seconds) is not int or self.period_seconds not in PERSONAL_PERIODS or
                self.account_context not in ('DEMO', 'REAL', 'UNKNOWN')):
            raise ValueError('unsupported or ambiguous scope')


@dataclass(frozen=True)
class Candle:
    candle_id: str
    scope: MarketScope
    start_utc: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    provider_id: str
    source_kind: str
    retrieved_at: datetime
    source_reference: str
    validation: EvidenceState
    closure: str
    authorization: str
    freshness: str
    eligibility: EvidenceState = EvidenceState.BLOCKED


@dataclass(frozen=True)
class Issue:
    row: int | None
    code: str


@dataclass(frozen=True)
class AdapterBatch:
    provider_id: str
    scope: MarketScope
    source_kind: str
    source_reference: str
    retrieved_at: datetime
    state: EvidenceState
    candles: tuple[Candle, ...]
    issues: tuple[Issue, ...]
    authorization: str
    feed_freshness: str
    eligibility: EvidenceState = EvidenceState.BLOCKED
    error: str | None = None

    def preview(self):
        return {'provider_id':self.provider_id, 'source_kind':self.source_kind,
                'scope':{'asset':self.scope.asset, 'market_type':self.scope.market_type,
                         'period_seconds':self.scope.period_seconds, 'account_context_claim':self.scope.account_context},
                'source_reference':self.source_reference, 'retrieved_at':self.retrieved_at.isoformat(),
                'state':self.state.value, 'authorization':self.authorization, 'feed_freshness':self.feed_freshness,
                'eligibility':self.eligibility.value, 'candle_count':len(self.candles),
                'first_start':self.candles[0].start_utc.isoformat() if self.candles else None,
                'last_start':self.candles[-1].start_utc.isoformat() if self.candles else None,
                'issues':[{'row':i.row,'code':i.code} for i in self.issues], 'error':self.error,
                'account_verification':'UNVERIFIED', 'broker_compatibility':'UNKNOWN', 'decision':'BLOCK'}


class CandleAdapter(ABC):
    """Contract for independently implemented, read-only adapters.

    Runtime exposure or live approval requires a separately reviewed server-owned
    policy and verifier. This interface does not confer those permissions.
    """
    @abstractmethod
    def fetch(self, scope: MarketScope, *, now: datetime) -> AdapterBatch:
        raise NotImplementedError


def _utc(value):
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError('timezone-aware retrieval time required')
    return value.astimezone(timezone.utc)


def _identity(provider, source_kind, scope, start, reference):
    value = [provider, source_kind, scope.asset, scope.market_type, scope.period_seconds,
             scope.account_context, start.isoformat(), reference]
    return hashlib.sha256(json.dumps(value, separators=(',', ':')).encode('utf-8')).hexdigest()


class LocalCsvAdapter(CandleAdapter):
    """Strict, all-or-nothing local historical import, never a live source."""
    def __init__(self, raw: bytes):
        if not isinstance(raw, bytes) or len(raw) > MAX_BYTES:
            raise ValueError('CSV must be bytes up to 100000 bytes')
        self._raw = raw

    def fetch(self, scope: MarketScope, *, now: datetime) -> AdapterBatch:
        if not isinstance(scope, MarketScope) or scope.account_context not in ('DEMO','REAL'):
            raise ValueError('explicit account claim required for import')
        now = _utc(now)
        reference = 'sha256:' + hashlib.sha256(self._raw).hexdigest()
        issues = []
        records = []
        def result(state, error=None):
            return AdapterBatch('local-csv-v1', scope, 'USER_CSV_UNVERIFIED', reference, now, state,
                                tuple(records) if not issues else (), tuple(issues), 'USER_PROVIDED_NOT_VERIFIED',
                                'NOT_LIVE', error=error)
        try:
            text = self._raw.decode('utf-8-sig')
            reader = csv.reader(io.StringIO(text, newline=''), strict=True)
            header = next(reader, None)
            if not header or len(header) != len(set(header)) or not REQUIRED <= set(header) or not set(header) <= REQUIRED | OPTIONAL:
                issues.append(Issue(None, 'INVALID_SCHEMA')); return result(EvidenceState.REJECTED, 'INVALID_SCHEMA')
            previous = None
            for row_number, values in enumerate(reader, 2):
                if row_number > MAX_ROWS + 1:
                    issues.append(Issue(row_number, 'TOO_MANY_ROWS')); break
                if len(values) != len(header):
                    issues.append(Issue(row_number, 'MALFORMED_ROW')); continue
                row = dict(zip(header, values))
                expected = {'asset':scope.asset, 'market_type':scope.market_type,
                            'timeframe_seconds':str(scope.period_seconds), 'account_context':scope.account_context}
                if any(k in row and row[k] != v for k, v in expected.items()):
                    issues.append(Issue(row_number, 'SCOPE_MISMATCH')); continue
                try:
                    bar = parse_row(row, scope.period_seconds)
                except (ValueError, TypeError, ArithmeticError, OverflowError):
                    issues.append(Issue(row_number, 'INVALID_TIMESTAMP_OR_OHLC')); continue
                stamp = bar['t']
                if previous is not None:
                    delta = (stamp - previous).total_seconds()
                    if delta == 0: issues.append(Issue(row_number, 'DUPLICATE_TIMESTAMP'))
                    elif delta < 0: issues.append(Issue(row_number, 'OUT_OF_ORDER'))
                    elif delta != scope.period_seconds: issues.append(Issue(row_number, 'MISSING_INTERVAL'))
                previous = stamp
                if stamp.timestamp() + scope.period_seconds > now.timestamp():
                    issues.append(Issue(row_number, 'INCOMPLETE_OR_FUTURE'))
                records.append(Candle(_identity('local-csv-v1', 'USER_CSV_UNVERIFIED', scope, stamp, reference),
                    scope, stamp, bar['o'], bar['h'], bar['l'], bar['c'], 'local-csv-v1', 'USER_CSV_UNVERIFIED',
                    now, reference, EvidenceState.VALIDATED, 'IMPORTED_CLOSURE_UNVERIFIED',
                    'USER_PROVIDED_NOT_VERIFIED', 'NOT_LIVE'))
            if not records and not issues: issues.append(Issue(None, 'NO_ROWS'))
        except UnicodeError:
            issues.append(Issue(None, 'INVALID_UTF8'))
        except csv.Error:
            issues.append(Issue(None, 'MALFORMED_CSV'))
        if issues: return result(EvidenceState.REJECTED, 'IMPORT_REJECTED')
        return result(EvidenceState.VALIDATED)


class TwelveDataAdapter(CandleAdapter):
    """Existing optional public API wrapper, NORMAL FX research only.

    Its provider identity, entitlement, delivery timestamps and candle closure
    cannot be independently authenticated here. No client-supplied trust flags.
    """
    def fetch(self, scope: MarketScope, *, now: datetime) -> AdapterBatch:
        if not isinstance(scope, MarketScope) or scope.account_context != 'UNKNOWN':
            raise ValueError('external feed has no verified account context')
        now = _utc(now)
        intervals = {60:'1min',300:'5min',900:'15min'}
        if scope.period_seconds not in intervals:
            return AdapterBatch('twelvedata-v1', scope, 'EXTERNAL_PROVIDER_UNVERIFIED', '', now,
                EvidenceState.BLOCKED, (), (), 'ENTITLEMENT_NOT_VERIFIED', 'UNKNOWN', error='UNSUPPORTED_TIMEFRAME')
        if __package__:
            from .market_data import fetch_twelve_data, FeedUnavailable
        else:
            from market_data import fetch_twelve_data, FeedUnavailable
        try:
            response = fetch_twelve_data(scope.asset, scope.market_type, intervals[scope.period_seconds], now.timestamp())
            if (not isinstance(response, dict) or set(response) != {'source','pair','market_type','broker_compatible','candles'} or
                response['source'] != 'Twelve Data' or response['pair'] != scope.asset or response['market_type'] != 'NORMAL' or
                response['broker_compatible'] is not False or not isinstance(response['candles'], list) or
                not 1 <= len(response['candles']) <= 500):
                raise FeedUnavailable('unexpected provider result')
            canonical = json.dumps(response['candles'], sort_keys=True, separators=(',', ':'), allow_nan=False)
            reference = 'sha256:' + hashlib.sha256(canonical.encode()).hexdigest()
            records = []; previous = None
            for row in response['candles']:
                if not isinstance(row, dict) or set(row) != {'timestamp','open','high','low','close'}:
                    raise FeedUnavailable('malformed candle')
                epoch = row['timestamp']
                if type(epoch) not in (int,float) or not 0 <= epoch <= now.timestamp() or epoch % scope.period_seconds:
                    raise FeedUnavailable('invalid candle time')
                stamp = datetime.fromtimestamp(epoch, timezone.utc)
                if stamp.microsecond or stamp.timestamp() + scope.period_seconds > now.timestamp() or (previous and (stamp-previous).total_seconds() != scope.period_seconds):
                    raise FeedUnavailable('invalid candle sequence')
                op, hi, lo, cl = (price(row[k]) for k in ('open','high','low','close'))
                if hi < max(op, lo, cl) or lo > min(op, hi, cl): raise FeedUnavailable('invalid OHLC')
                records.append(Candle(_identity('twelvedata-v1','EXTERNAL_PROVIDER_UNVERIFIED',scope,stamp,'twelvedata-v1'),
                    scope, stamp, op, hi, lo, cl, 'twelvedata-v1', 'EXTERNAL_PROVIDER_UNVERIFIED', now, reference,
                    EvidenceState.VALIDATED, 'PROVIDER_CLOSURE_NOT_VERIFIED', 'ENTITLEMENT_NOT_VERIFIED', 'DELIVERY_ONLY_UNVERIFIED'))
                previous = stamp
            if not 0 <= (now - records[-1].start_utc).total_seconds() - scope.period_seconds <= 2 * scope.period_seconds:
                return AdapterBatch('twelvedata-v1',scope,'EXTERNAL_PROVIDER_UNVERIFIED',reference,now,
                    EvidenceState.STALE,(),(), 'ENTITLEMENT_NOT_VERIFIED','STALE', error='STALE_FEED')
            return AdapterBatch('twelvedata-v1',scope,'EXTERNAL_PROVIDER_UNVERIFIED',reference,now,
                EvidenceState.VALIDATED,tuple(records),(), 'ENTITLEMENT_NOT_VERIFIED','DELIVERY_ONLY_UNVERIFIED')
        except (FeedUnavailable, TypeError, ValueError, KeyError, OverflowError, ArithmeticError, OSError):
            return AdapterBatch('twelvedata-v1',scope,'EXTERNAL_PROVIDER_UNVERIFIED','',now,
                EvidenceState.BLOCKED,(),(), 'ENTITLEMENT_NOT_VERIFIED','UNKNOWN', error='PROVIDER_UNAVAILABLE_OR_INVALID')


def eligible_live_analysis(batch):
    """No verified issuer/policy exists; never trust arbitrary batch fields.

    This is the single intended admission boundary for future live modules.
    It intentionally admits nothing until a concrete server-owned verifier,
    authorized source, closure and scope policy are implemented and reviewed.
    """
    return {'state':EvidenceState.BLOCKED.value, 'decision':'WAIT',
            'reasons':['NO_APPROVED_VERIFIED_ISSUER','NO_VERIFIED_CANDLE_CLOSURE',
                       'NO_VERIFIED_ACCOUNT_OR_BROKER_SCOPE'],
            'indicators':'BLOCK','patterns':'BLOCK','zones':'BLOCK','mtf':'BLOCK',
            'verified_history':'BLOCK','early_prediction':'BLOCK','confirmed_signal':'BLOCK',
            'k3':'BLOCKED'}
