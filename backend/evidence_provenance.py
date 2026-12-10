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
    from .critical_gates import DUAL_GATE_IDS
else:
    from gate_evaluation import Evidence, evaluate_gates
    from critical_gates import DUAL_GATE_IDS

PROVENANCE_LEVELS = frozenset(('CLIENT_CLAIM', 'SCREEN_ESTIMATED', 'LOCALLY_OBSERVED', 'SOURCE_AUTHENTICATED', 'VERIFIED'))


# Context prerequisites, not trust grants: no live VERIFIED issuer exists.
# Header identity/classification do not require a candle frame; all other
# condition inputs need a timeframe, and frame-dependent checks need a frame.
HEADER_GATES = frozenset(('TARGET_APP_CHART', 'PAIR_VERIFIED', 'MARKET_CLASSIFICATION', 'SOURCE_QUALITY'))
FRAME_GATES = frozenset(('SCREEN_CURRENT', 'EXTRACTION_QUALITY', 'CANDLE_INTEGRITY', 'SOURCE_SCREEN_CONFLICT',
                         'FINAL_RESCAN', 'FINAL_PRICE_CANDLE_REVALIDATION', 'MODEL_ANALYSIS_REVISION'))
PROVENANCE_FIELDS = frozenset(('source_identity', 'source_type', 'status', 'verification_method', 'acquired_at',
                               'claimed_observed_at', 'expires_at', 'asset_claim', 'market_type_claim',
                               'timeframe_seconds', 'frame_id', 'generation', 'revision', 'integrity', 'validation'))


def validate_live_provenance(gate_id, provenance, *, now, asset, market_type, generation, revision):
    """Validate the *available* header provenance against a gate's context.

    This intentionally has no API for issuing SOURCE_AUTHENTICATED or VERIFIED
    records. A client-supplied label cannot become proof; more trusted producers
    and gate-specific corroboration must be implemented independently. Every
    result is a blocking reason, never a PASS or authorization.
    """
    if gate_id not in DUAL_GATE_IDS:
        raise ValueError('unknown gate')
    if provenance is None:
        return 'EVIDENCE_UNAVAILABLE'
    if not isinstance(provenance, dict) or set(provenance) != PROVENANCE_FIELDS:
        return 'MALFORMED_PROVENANCE'
    p = provenance
    if (p['status'] != 'CLIENT_CLAIM' or p['source_identity'] != 'LOCAL_CLIENT_UNVERIFIED' or
        p['source_type'] != 'ACCESSIBILITY_HEADER_CLAIM' or
        p['verification_method'] != 'SCHEMA_ONLY_NO_SOURCE_VERIFICATION' or
        p['integrity'] != 'NOT_AUTHENTICATED' or p['validation'] != 'SCHEMA_CHECKED_UNVERIFIED'):
        return 'UNSUPPORTED_OR_FORGED_SOURCE'
    if (any(type(p[k]) not in (int, float) or not math.isfinite(p[k]) for k in ('claimed_observed_at','acquired_at','expires_at')) or
        type(now) not in (int, float) or not math.isfinite(now) or
        not p['claimed_observed_at'] <= p['acquired_at'] <= now <= p['expires_at'] or
        p['expires_at'] - p['acquired_at'] > 300):
        return 'STALE_OR_INVALID_ACQUISITION'
    if (type(generation) is not int or type(revision) is not int or type(p['generation']) is not int or
        type(p['revision']) is not int or p['generation'] != generation or p['revision'] != revision or
        generation < 0 or revision < 1):
        return 'REVISION_MISMATCH'
    if (not isinstance(asset, str) or re.fullmatch(r'[A-Z]{3}/[A-Z]{3,4}', asset) is None or
        market_type not in ('NORMAL', 'OTC') or p['asset_claim'] != asset or p['market_type_claim'] != market_type):
        return 'MARKET_MISMATCH_OR_UNKNOWN'
    # Header observations do not carry frame IDs or timeframes. Do not accept
    # such fields as if accessibility had acquired or verified them.
    if p['timeframe_seconds'] is not None or p['frame_id'] is not None:
        return 'UNSUPPORTED_HEADER_CONTEXT'
    if gate_id in FRAME_GATES:
        return 'FRAME_UNAVAILABLE'
    if gate_id not in HEADER_GATES:
        return 'TIMEFRAME_UNAVAILABLE'
    return 'CLIENT_CLAIM_NOT_VERIFIED'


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
        self.last_evaluated_at = None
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
            self.last_evaluated_at = acquired_at
            self.reason = 'CLIENT_CLAIM'

    def evaluate(self, *, now, generation, revision, screen_claim=None, tracker_evidence=None, timeframe_claim=None, rescan_frame=None):
        if type(now) not in (int, float) or not math.isfinite(now):
            raise ValueError('invalid evidence evaluation time')
        with self.lock:
            claim = self.claim
            reason = self.reason
            if claim is not None and (claim.generation != generation or claim.revision != revision):
                claim = None; reason = 'REVISION_CHANGED'
            if claim is not None and (not claim.acquired_at <= now <= claim.expires_at or
                                      (self.last_evaluated_at is not None and now < self.last_evaluated_at)):
                # Expiry or a backwards clock is terminal for this revision: the
                # same claim must not reappear when wall time moves again.
                claim = self.claim = None
                reason = self.reason = 'EVIDENCE_STALE_OR_CLOCK_CHANGED'
            elif claim is not None:
                self.last_evaluated_at = now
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
            # Only our header issuer can populate evidence, and its context must
            # match the active immutable claim. The validator never grants trust.
            if provenance is not None:
                for gate_id in list(evidence):
                    result = validate_live_provenance(gate_id, provenance, now=now, asset=claim.asset,
                                                      market_type=claim.market_type, generation=generation, revision=revision)
                    if result != 'CLIENT_CLAIM_NOT_VERIFIED':
                        del evidence[gate_id]
            if screen_claim is not None and screen_claim['geometry_status'] in ('PARTIAL', 'MISSING'):
                # Supplied only by State after its lease/revision/freshness checks.
                # A local token cannot authenticate an Android frame or broker.
                evidence['SCREEN_CURRENT'] = Evidence({'frame_id': screen_claim['frame_id'],
                    'foreground': True, 'time': screen_claim['observed_at']}, screen_claim['observed_at'],
                    'UNVERIFIED', 'SCREEN', screen_claim['frame_id'])
                if screen_claim['geometry_status'] == 'PARTIAL':
                    if type(rescan_frame) is int and rescan_frame == screen_claim['frame_id']:
                        # A diagnostic frame is not an analysis, a candle or an OCR recheck.
                        evidence['FINAL_RESCAN'] = Evidence({'rescan_frame':rescan_frame, 'time':screen_claim['observed_at']},
                            screen_claim['observed_at'], 'UNVERIFIED', 'SCREEN', rescan_frame)
                    if type(timeframe_claim) is int and timeframe_claim in (60, 180, 300, 900, 1800, 3600, 14400):
                        # An OCR claim supplies no independent expected timeframe.
                        evidence['TIMEFRAME_VERIFIED'] = Evidence({'observed_seconds':timeframe_claim},
                            screen_claim['observed_at'], 'UNVERIFIED', 'OCR_ESTIMATE', screen_claim['frame_id'])
                    evidence['EXTRACTION_QUALITY'] = Evidence({'classification':'SCREEN_ESTIMATED'},
                        screen_claim['observed_at'], 'UNVERIFIED', 'SCREEN_ESTIMATED', screen_claim['frame_id'])
                    if (isinstance(tracker_evidence, Evidence) and tracker_evidence.quality == 'UNVERIFIED' and
                            tracker_evidence.source == 'SCREEN_ESTIMATED' and
                            tracker_evidence.frame_id == screen_claim['frame_id'] and
                            tracker_evidence.observed_at == screen_claim['observed_at'] and
                            tracker_evidence.candle_ref is None):
                        evidence['CANDLE_INTEGRITY'] = tracker_evidence
            report = evaluate_gates(evidence, now, {'max_evidence_age_seconds': self.ttl, 'max_age_seconds': 6})
            for gate in report['gates']:
                is_screen = screen_claim is not None and gate['id'] in evidence and gate['id'] in ('SCREEN_CURRENT', 'EXTRACTION_QUALITY', 'CANDLE_INTEGRITY', 'TIMEFRAME_VERIFIED', 'FINAL_RESCAN')
                gate_provenance = dict(provenance) if provenance is not None and gate['id'] in evidence and not is_screen else None
                gate['provenance'] = ({'status':'CLIENT_CLAIM', 'source_identity':'LOCAL_CLIENT_UNVERIFIED',
                    'source_type':'SCREEN_DIAGNOSTIC_CLAIM', 'verification_method':'SCHEMA_ONLY_NO_SOURCE_VERIFICATION',
                    'integrity':'NOT_AUTHENTICATED', 'frame_id':screen_claim['frame_id'],
                    'observed_at':screen_claim['observed_at'], 'acquired_at':screen_claim['acquired_at'],
                    'expires_at':screen_claim['expires_at'], 'generation':generation, 'revision':revision,
                    'timeframe_seconds':None, 'validation':'SCHEMA_CHECKED_UNVERIFIED'} if is_screen else gate_provenance)
                gate['provenance_validation'] = ('CLIENT_CLAIM_NOT_VERIFIED' if is_screen else validate_live_provenance(
                    gate['id'], gate_provenance, now=now, asset=claim.asset if claim else '',
                    market_type=claim.market_type if claim else 'UNKNOWN', generation=generation, revision=revision))
            report['provenance_status'] = reason
            # There is no frame, source verifier, trusted policy or final rescan.
            report['decision'] = 'WAIT'
            return report
