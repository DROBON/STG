"""Candidate-bound K3 framework. No authorized producer exists: PASS is impossible.

Tickets are server-generated, one-use and process-local. Untrusted envelope
claims can disqualify but cannot establish provenance or satisfy gates. A future
live integration requires an independently authenticated, candidate-bound fresh
acquisition and reviewed issuer/policy; this module does not invent one.
"""
from dataclasses import dataclass
import hashlib
import math
import re
import secrets
import threading
import time

if __package__:
    from .gate_evaluation import evaluate_gates, Evidence
    from .critical_gates import DUAL_GATE_IDS
else:
    from gate_evaluation import evaluate_gates, Evidence
    from critical_gates import DUAL_GATE_IDS

IDENT = re.compile(r'^[A-Za-z0-9_.:-]{1,128}$')
PAIR = re.compile(r'^[A-Z]{3}/[A-Z]{3,4}$')
MISSING = ('NO_APPROVED_ISSUER','NO_AUTHENTICATED_FINAL_ACQUISITION','NO_VERIFIED_BROKER_ACCOUNT_SCOPE',
           'NO_VERIFIED_INSTRUMENT_TIMEFRAME','NO_VERIFIED_CANDLE_IDENTITY','NO_VERIFIED_CANDLE_CLOSURE',
           'NO_VERIFIED_SOURCE_FRESHNESS','NO_AUTHENTICATED_GATE_EVIDENCE','LIVE_ADMISSION_DENY_ALL')


@dataclass(frozen=True)
class Candidate:
    candidate_id: str
    asset: str
    market_type: str
    account_context: str
    period_seconds: int
    candle_id: str
    direction: str
    revision: int

    def __post_init__(self):
        if (not isinstance(self.candidate_id,str) or not IDENT.fullmatch(self.candidate_id) or
            not isinstance(self.asset,str) or not PAIR.fullmatch(self.asset) or self.market_type not in ('NORMAL','OTC') or
            self.account_context not in ('DEMO','REAL') or type(self.period_seconds) is not int or not 1 <= self.period_seconds <= 86400 or
            not isinstance(self.candle_id,str) or not IDENT.fullmatch(self.candle_id) or self.direction not in ('UP','DOWN') or
            type(self.revision) is not int or not 0 <= self.revision <= 2**53): raise ValueError('invalid candidate')


class K3Evaluator:
    """One-use nonce ledger and mandatory-gate re-evaluation, deny-all policy.

    Caller must issue a ticket in-process after a candidate exists. Neither
    tickets nor candidate claims establish trust. No API accepts a verifier,
    policy, PASS flag or gate result from the caller.
    """
    def __init__(self, *, monotonic=time.monotonic, wall_clock=time.time):
        self._monotonic = monotonic; self._wall = wall_clock
        self._tickets = {}; self._audit = []; self._lock = threading.Lock()

    def issue(self, candidate):
        if type(candidate) is not Candidate: raise ValueError('candidate required')
        mono, wall = self._monotonic(), self._wall()
        if not all(type(x) in (int,float) and math.isfinite(x) for x in (mono,wall)): raise ValueError('invalid clock')
        with self._lock:
            self._tickets = {k:v for k,v in self._tickets.items() if 0 <= mono-v[1] <= 15}
            if len(self._tickets) >= 64: raise ValueError('ticket capacity reached')
            ticket = secrets.token_urlsafe(32)
            self._tickets[ticket] = (candidate,mono,wall)
        return ticket

    def evaluate(self, ticket, candidate, envelope):
        return self._evaluate(ticket, candidate, envelope, unavailable=False)

    def evaluate_unavailable(self, ticket, candidate):
        """Burn a ticket and recheck gates when no final acquisition exists."""
        return self._evaluate(ticket, candidate, None, unavailable=True)

    def _evaluate(self, ticket, candidate, envelope, *, unavailable):
        mono, wall = self._monotonic(), self._wall()
        if not all(type(x) in (int,float) and math.isfinite(x) for x in (mono,wall)): raise ValueError('invalid clock')
        # Always burn a recognized ticket on an attempted evaluation, even failure.
        with self._lock:
            issued = self._tickets.pop(ticket, None) if isinstance(ticket,str) and len(ticket) <= 128 else None
            failures = []
            if issued is None: failures.append('UNKNOWN_OR_REUSED_NONCE')
            else:
                original, created_mono, created_wall = issued
                if not 0 <= mono-created_mono <= 15 or not 0 <= wall-created_wall <= 15 or abs((mono-created_mono)-(wall-created_wall)) > 2:
                    failures.append('NONCE_EXPIRED_OR_CLOCK_CHANGED')
                if type(candidate) is not Candidate or candidate != original:
                    failures.append('CANDIDATE_SCOPE_OR_REVISION_MISMATCH')
            if unavailable:
                pass  # No acquisition time, candle or envelope is invented.
            elif not isinstance(envelope,dict) or len(envelope) != 11 or set(envelope) != {'candidate_id','asset','market_type','account_context','period_seconds','candle_id','direction','revision','acquired_at','closure','evidence'}:
                failures.append('MALFORMED_ENVELOPE')
            elif issued:
                original = issued[0]
                fields = ('candidate_id','asset','market_type','account_context','period_seconds','candle_id','direction','revision')
                if any(type(envelope[k]) is not type(getattr(original,k)) or envelope[k] != getattr(original,k) for k in fields):
                    failures.append('ENVELOPE_BINDING_MISMATCH')
                acquired = envelope['acquired_at']
                if type(acquired) not in (float,int) or not math.isfinite(acquired) or not issued[2] <= acquired <= wall or wall-acquired > 10:
                    failures.append('FINAL_ACQUISITION_STALE_OR_INVALID')
                if envelope['closure'] != 'CLOSED': failures.append('CLOSURE_NOT_CLAIMED')
                if not isinstance(envelope['evidence'],dict) or len(envelope['evidence']) > len(DUAL_GATE_IDS) or set(envelope['evidence']) - set(DUAL_GATE_IDS):
                    failures.append('INVALID_GATE_EVIDENCE')
            # Re-evaluate all gate claims, but downgrade every input to
            # UNVERIFIED regardless of self-declared issuer/quality. Claims may
            # expose contradictions; they can never establish a positive gate.
            claims = {}
            if (isinstance(envelope,dict) and isinstance(envelope.get('evidence'),dict) and
                    len(envelope['evidence']) <= len(DUAL_GATE_IDS)):
                for gate_id, item in envelope['evidence'].items():
                    if gate_id in DUAL_GATE_IDS and type(item) is Evidence and isinstance(item.values,dict) and len(item.values) <= 24:
                        claims[gate_id] = Evidence(dict(item.values), item.observed_at, 'UNVERIFIED', 'UNAUTHENTICATED_CLAIM', item.frame_id, item.candle_ref)
            gate_report = evaluate_gates(claims, wall, {'max_evidence_age_seconds':10})
            if any(g['status'] == 'FAIL' for g in gate_report['gates']): failures.append('GATE_CONTRADICTION')
            record = {'status':'FAIL' if failures else 'BLOCKED', 'decision':'WAIT', 'performed':True,
                      'nonce_hash':hashlib.sha256(ticket.encode()).hexdigest() if isinstance(ticket,str) and len(ticket)<=128 else None,
                      'candidate_id':issued[0].candidate_id if issued else None, 'evaluated_at':wall,
                      'failures':failures, 'missing_requirements':list(MISSING),
                      'gate_report':gate_report, 'authorization':'DENY_ALL',
                      'note':'All mandatory gates re-evaluated with untrusted claims only; no authenticated evidence or PASS path exists.'}
            import copy
            self._audit.append(copy.deepcopy(record))
            if len(self._audit)>256: self._audit.pop(0)
            return record

    def audit(self):
        # Defensive copy prevents callers from altering the auditable records.
        import copy
        with self._lock: return copy.deepcopy(self._audit)
