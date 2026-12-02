"""Server-owned provenance for untrusted local accessibility claims.

No authentication of an app, broker, feed, chart or candle is implied. The
ledger has no VERIFIED/SOURCE_AUTHENTICATED issuer. Local token access only
protects transport to the bridge and does not authenticate the claim's origin.
"""
from dataclasses import dataclass
import math
import re
import threading

if __package__:
    from .gate_evaluation import Evidence, evaluate_gates
else:
    from gate_evaluation import Evidence, evaluate_gates

PROVENANCE_LEVELS = frozenset(('CLIENT_CLAIM', 'SCREEN_ESTIMATED', 'LOCALLY_OBSERVED', 'SOURCE_AUTHENTICATED', 'VERIFIED'))


@dataclass(frozen=True)
class Claim:
    claimed_at: float
    acquired_at: float
    expires_at: float
    asset: str
    market_type: str
    generation: int
    revision: int
    validation: str


class LiveEvidenceLedger:
    """Only issues CLIENT_CLAIM observations; cannot upgrade, authenticate or verify.

    The issuer is internal and the bridge never accepts evidence, source identity,
    verification status, frame IDs, policies or gate results from a client.
    A duplicate timestamp is deliberately ineligible as fresh evidence even if
    the legacy event endpoint accepts it for backwards compatibility.
    """
    def __init__(self, ttl):
        if type(ttl) is not int or not 1 <= ttl <= 300:
            raise ValueError('invalid evidence TTL')
        self.ttl = ttl
        self.lock = threading.Lock()
        self.last_claimed_at = None
        self.last_revision = 0
        self.claim = None
        self.reason = 'NO_EVIDENCE'

    def record_client_claim(self, *, claimed_at, acquired_at, asset, market_type, generation, revision):
        if (type(claimed_at) not in (int, float) or type(acquired_at) not in (int, float) or
                not math.isfinite(claimed_at) or not math.isfinite(acquired_at) or
                type(generation) is not int or generation < 0 or type(revision) is not int or revision < 1 or
                not isinstance(asset, str) or (asset and re.fullmatch(r'[A-Z]{3}/[A-Z]{3,4}', asset) is None) or
                market_type not in ('NORMAL', 'OTC', 'UNKNOWN') or (not asset) != (market_type == 'UNKNOWN')):
            raise ValueError('invalid client claim')
        with self.lock:
            if revision <= self.last_revision:
                self.claim = None; self.reason = 'REPLAYED_REVISION'
                return
            self.last_revision = revision
            # Future or stale client clocks never advance the evidence watermark.
            if not 0 <= acquired_at - claimed_at <= self.ttl:
                self.claim = None; self.reason = 'STALE_OR_FUTURE_CLAIM'
                return
            if self.last_claimed_at is not None and claimed_at <= self.last_claimed_at:
                self.claim = None; self.reason = 'REPLAYED_OR_OUT_OF_ORDER_CLAIM'
                return
            self.last_claimed_at = claimed_at
            if not asset or market_type == 'UNKNOWN':
                self.claim = None; self.reason = 'MARKET_UNKNOWN'
                return
            self.claim = Claim(claimed_at, acquired_at, min(claimed_at + self.ttl, acquired_at + self.ttl),
                               asset, market_type, generation, revision, 'SCHEMA_CHECKED_UNVERIFIED')
            self.reason = 'CLIENT_CLAIM'

    def evaluate(self, *, now, generation, revision):
        if type(now) not in (int, float) or not math.isfinite(now):
            raise ValueError('invalid evidence evaluation time')
        with self.lock:
            claim = self.claim
            reason = self.reason
            if claim is not None and (claim.generation != generation or claim.revision != revision):
                claim = None; reason = 'REVISION_CHANGED'
            if claim is not None and not claim.acquired_at <= now <= claim.expires_at:
                claim = None; reason = 'EVIDENCE_STALE_OR_CLOCK_CHANGED'
            evidence = {}
            provenance = None
            if claim is not None:
                # Both items are derived from exactly the same *unverified* client claim.
                evidence['PAIR_VERIFIED'] = Evidence({'observed_pair': claim.asset}, claim.acquired_at, 'UNVERIFIED', 'ACCESSIBILITY')
                evidence['MARKET_CLASSIFICATION'] = Evidence({'header_type': claim.market_type}, claim.acquired_at, 'UNVERIFIED', 'ACCESSIBILITY')
                provenance = {
                    'source_identity': 'LOCAL_CLIENT_UNVERIFIED', 'source_type': 'ACCESSIBILITY_HEADER_CLAIM',
                    'status': 'CLIENT_CLAIM', 'verification_method': 'SCHEMA_ONLY_NO_SOURCE_VERIFICATION',
                    'acquired_at': claim.acquired_at, 'claimed_observed_at': claim.claimed_at, 'expires_at': claim.expires_at,
                    'asset_claim': claim.asset, 'market_type_claim': claim.market_type, 'timeframe_seconds': None,
                    'frame_id': None, 'generation': claim.generation, 'revision': claim.revision,
                    'integrity': 'NOT_AUTHENTICATED', 'validation': claim.validation,
                }
            report = evaluate_gates(evidence, now, {'max_evidence_age_seconds': self.ttl})
            for gate in report['gates']:
                gate['provenance'] = dict(provenance) if provenance is not None and gate['id'] in evidence else None
            report['provenance_status'] = reason
            # There is no frame, source verifier, trusted policy or final rescan.
            report['decision'] = 'WAIT'
            return report
