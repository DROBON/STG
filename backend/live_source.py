"""Authenticated live-source boundary, deliberately unconfigured.

Source implementations return *claims*, never authority. There is currently no
approved issuer, account-binding verifier or closure verifier. No adapter object,
configuration file, request, token or self-declared status can register one.
Only a future reviewed server-owned issuer policy may change that boundary.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from enum import Enum
import re

if __package__:
    from .candle_intelligence import PERSONAL_FOREX_CANDIDATES, PERSONAL_PERIODS, price
else:
    from candle_intelligence import PERSONAL_FOREX_CANDIDATES, PERSONAL_PERIODS, price

SAFE_ID = re.compile(r'^[A-Za-z0-9_.:-]{1,128}$')


class SourceKind(str, Enum):
    USER_IMPORT = 'USER_IMPORT'
    HISTORICAL_RESEARCH = 'HISTORICAL_RESEARCH'
    SCREEN_OBSERVATION = 'SCREEN_OBSERVATION'
    AUTHORIZED_LIVE_MARKET = 'AUTHORIZED_LIVE_MARKET'
    BROKER_ACCOUNT_IDENTITY = 'BROKER_ACCOUNT_IDENTITY'


@dataclass(frozen=True)
class LiveScope:
    asset: str
    market_type: str
    account_context: str
    account_ref: str  # Opaque private broker/account reference; never credentials.
    period_seconds: int

    def __post_init__(self):
        if (not isinstance(self.asset,str) or self.asset not in PERSONAL_FOREX_CANDIDATES or
            self.market_type != 'NORMAL' or self.account_context not in ('DEMO','REAL') or
            not isinstance(self.account_ref,str) or not SAFE_ID.fullmatch(self.account_ref) or
            type(self.period_seconds) is not int or self.period_seconds not in PERSONAL_PERIODS):
            raise ValueError('invalid live scope')


@dataclass(frozen=True)
class AcquisitionRequest:
    candidate_id: str
    candidate_revision: int
    source_id: str
    scope: LiveScope
    candle_id: str
    nonce_hash: str

    def __post_init__(self):
        if (not isinstance(self.candidate_id,str) or not SAFE_ID.fullmatch(self.candidate_id) or
            type(self.candidate_revision) is not int or not 0 <= self.candidate_revision <= 2**53 or
            not isinstance(self.source_id,str) or not SAFE_ID.fullmatch(self.source_id) or
            type(self.scope) is not LiveScope or not isinstance(self.candle_id,str) or not SAFE_ID.fullmatch(self.candle_id) or
            not isinstance(self.nonce_hash,str) or not re.fullmatch(r'[0-9a-f]{64}',self.nonce_hash)):
            raise ValueError('invalid acquisition request')


@dataclass(frozen=True)
class LiveCandleClaim:
    """Untrusted producer claims, never an admitted verified-live candle."""
    source_id: str
    source_kind: SourceKind
    scope: LiveScope
    candle_id: str
    market_start: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    acquired_at: datetime
    authorization_evidence: str
    account_evidence: str
    ohlc_evidence: str
    closure_evidence: str
    acquisition_reference: str
    candidate_id: str
    candidate_revision: int
    nonce_hash: str


class AuthenticatedLiveSource(ABC):
    """Future provider-facing interface; implementation alone is not approval.

    A source may only produce claims; source authorization, account binding,
    timestamps, closure and independently corroborated provenance must be
    verified by a server-owned policy that is not supplied by the adapter.
    """
    @abstractmethod
    def acquire(self, request: AcquisitionRequest) -> LiveCandleClaim:
        raise NotImplementedError


@dataclass(frozen=True)
class AdmissionResult:
    state: str
    reasons: tuple[str, ...]
    source_identity: str | None = None
    candle_identity: str | None = None

    def public(self):
        # No private account reference, raw evidence, credentials or OHLC.
        return {'state':self.state, 'decision':'WAIT', 'reasons':list(self.reasons),
                'source_identity':self.source_identity, 'candle_identity':self.candle_identity}


MISSING = ('NO_APPROVED_SOURCE_ISSUER','NO_INDEPENDENT_AUTHORIZATION_VERIFIER',
           'NO_VERIFIED_BROKER_ACCOUNT_BINDING','NO_VERIFIED_INSTRUMENT_TIMEFRAME',
           'NO_AUTHENTICATED_OHLC_PROVENANCE','NO_INDEPENDENT_CLOSURE_EVIDENCE',
           'NO_AUTHENTICATED_FEED_FRESHNESS','LIVE_ADMISSION_DENY_ALL')


def _utc(value):
    try:
        return isinstance(value,datetime) and value.tzinfo is not None and value.utcoffset() == timedelta(0)
    except (ValueError, TypeError, OverflowError):
        return False


def inspect_claim(claim, request, *, now):
    """Check contradictions only; a fully consistent claim is still BLOCKED.

    This never verifies any source, credential, evidence string or account.
    An elapsed candle period cannot establish independently verified closure.
    """
    if type(request) is not AcquisitionRequest or not _utc(now): raise ValueError('invalid acquisition context')
    contradictions = []
    if type(claim) is not LiveCandleClaim:
        contradictions.append('MISSING_OR_UNSUPPORTED_CLAIM')
    else:
        if claim.source_kind is not SourceKind.AUTHORIZED_LIVE_MARKET: contradictions.append('UNSUPPORTED_SOURCE_KIND')
        if claim.source_id != request.source_id: contradictions.append('SOURCE_MISMATCH')
        if type(claim.scope) is not LiveScope or claim.scope != request.scope: contradictions.append('SCOPE_MISMATCH')
        if (claim.candidate_id != request.candidate_id or type(claim.candidate_revision) is not int or
            claim.candidate_revision != request.candidate_revision or claim.nonce_hash != request.nonce_hash):
            contradictions.append('CANDIDATE_OR_NONCE_MISMATCH')
        if claim.candle_id != request.candle_id: contradictions.append('CANDLE_ID_MISMATCH')
        if not _utc(claim.acquired_at) or not 0 <= (now-claim.acquired_at).total_seconds() <= 10:
            contradictions.append('STALE_OR_INVALID_ACQUISITION')
        try:
            if not _utc(claim.market_start) or claim.market_start.microsecond or claim.market_start.timestamp() % request.scope.period_seconds:
                raise ValueError()
            end = claim.market_start + timedelta(seconds=request.scope.period_seconds)
            if end > now or (_utc(claim.acquired_at) and claim.acquired_at < end): raise ValueError()
            if (now-end).total_seconds() > 2 * request.scope.period_seconds:
                contradictions.append('STALE_MARKET_CANDLE')
        except (ValueError,TypeError,OverflowError,OSError):
            contradictions.append('INVALID_MARKET_TIME_OR_INCOMPLETE')
        try:
            if any(type(v) is not Decimal for v in (claim.open,claim.high,claim.low,claim.close)): raise ValueError()
            op,hi,lo,cl = (price(str(v)) for v in (claim.open,claim.high,claim.low,claim.close))
            if hi < max(op,lo,cl) or lo > min(op,hi,cl): raise ValueError()
        except (ValueError,TypeError,ArithmeticError,OverflowError):
            contradictions.append('INVALID_OHLC')
        for field in ('authorization_evidence','account_evidence','ohlc_evidence','closure_evidence','acquisition_reference'):
            val = getattr(claim,field)
            if not isinstance(val,str) or not val or len(val) > 256:
                contradictions.append('MISSING_'+field.upper())
    return AdmissionResult('REJECTED' if contradictions else 'BLOCKED',tuple(contradictions)+MISSING)


class LiveAcquisitionService:
    """Server-owned, empty source registry. No request can register a producer."""
    def acquire(self, request):
        if type(request) is not AcquisitionRequest: raise ValueError('invalid request')
        # No source callback is invoked; no fake timestamps, prices or evidence.
        return AdmissionResult('BLOCKED', ('SOURCE_NOT_CONFIGURED','FRESH_ACQUISITION_NOT_PERFORMED') + MISSING)

    def status(self):
        return {'state':'BLOCKED','configured_sources':0,'decision':'WAIT','reasons':list(MISSING)}
