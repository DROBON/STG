"""Candidate/source-bound K3 orchestration with an empty live source registry.

No public endpoint exposes this service. It attempts only the server-owned
unconfigured acquisition service; no caller can provide an adapter or verifier.
A missing source yields BLOCKED and the 28 gates are still re-evaluated.
"""
import hashlib
import threading
import time

if __package__:
    from .k3_evaluator import K3Evaluator, Candidate
    from .live_source import LiveAcquisitionService, LiveScope, AcquisitionRequest, AdmissionResult, SAFE_ID, MISSING
else:
    from k3_evaluator import K3Evaluator, Candidate
    from live_source import LiveAcquisitionService, LiveScope, AcquisitionRequest, AdmissionResult, SAFE_ID, MISSING


class LiveK3Coordinator:
    def __init__(self):
        self._evaluator = K3Evaluator()
        self._source = LiveAcquisitionService()
        self._pending = {}
        self._lock = threading.Lock()

    def source_status(self):
        return self._source.status()

    def issue(self, candidate, source_id, scope):
        if type(candidate) is not Candidate or type(scope) is not LiveScope or not isinstance(source_id,str) or not SAFE_ID.fullmatch(source_id):
            raise ValueError('invalid candidate, source or scope')
        # Reconstruct immutable snapshots rather than retaining caller objects.
        candidate = Candidate(**candidate.__dict__)
        scope = LiveScope(**scope.__dict__)
        if (candidate.asset,candidate.market_type,candidate.account_context,candidate.period_seconds) != (
                scope.asset,scope.market_type,scope.account_context,scope.period_seconds):
            raise ValueError('candidate and source scope differ')
        now, wall = time.monotonic(), time.time()
        with self._lock:
            self._pending = {key:value for key,value in self._pending.items() if 0 <= now-value[3] <= 15}
            if len(self._pending) >= 64: raise ValueError('K3 ticket capacity reached')
            ticket = self._evaluator.issue(candidate)
            self._pending[ticket] = (candidate,source_id,scope,now,wall)
            return ticket

    def evaluate(self, ticket, candidate, source_id, scope):
        # Reserve/burn before any acquisition. Duplicate concurrent calls never
        # obtain an acquisition; failed or expired work cannot be retried.
        with self._lock:
            item = self._pending.pop(ticket,None) if isinstance(ticket,str) and len(ticket)<=128 else None
        mismatch = []
        if item is None:
            mismatch.append('UNKNOWN_OR_REUSED_NONCE')
        else:
            original, bound_source, bound_scope, issued, issued_wall = item
            elapsed, wall_elapsed = time.monotonic()-issued, time.time()-issued_wall
            if not 0 <= elapsed <= 15 or not 0 <= wall_elapsed <= 15 or abs(elapsed-wall_elapsed) > 2:
                mismatch.append('NONCE_EXPIRED_OR_CLOCK_CHANGED')
            if type(candidate) is not Candidate or candidate != original: mismatch.append('CANDIDATE_SCOPE_OR_REVISION_MISMATCH')
            if source_id != bound_source: mismatch.append('SOURCE_MISMATCH')
            if type(scope) is not LiveScope or scope != bound_scope: mismatch.append('SCOPE_MISMATCH')
        acquisition = None
        if not mismatch:
            request = AcquisitionRequest(original.candidate_id,original.revision,bound_source,bound_scope,
                                         original.candle_id,hashlib.sha256(ticket.encode()).hexdigest())
            # This calls the fixed server-owned service, not a submitted adapter.
            # The currently empty registry always returns a blocked result.
            try:
                acquisition = self._source.acquire(request)
                if (type(acquisition) is not AdmissionResult or acquisition.state != 'BLOCKED' or
                    acquisition.reasons != ('SOURCE_NOT_CONFIGURED','FRESH_ACQUISITION_NOT_PERFORMED') + MISSING or
                    acquisition.source_identity is not None or acquisition.candle_identity is not None):
                    acquisition = AdmissionResult('BLOCKED',('UNSUPPORTED_ACQUISITION_RESULT',) + MISSING)
            except Exception:
                # Do not expose provider exception text or reuse the ticket.
                acquisition = AdmissionResult('BLOCKED',('ACQUISITION_FAILED',) + MISSING)
        # Unavailable is not a fabricated envelope, and cannot yield K3 PASS.
        # A duplicate may race the legitimate caller after reservation. Never
        # let it consume the legitimate evaluator's still-in-flight ticket.
        evaluator = self._evaluator if item is not None else K3Evaluator()
        checked = evaluator.evaluate_unavailable(ticket,candidate)
        failures = list(dict.fromkeys(checked['failures'] + mismatch))
        return {'status':'FAIL' if failures else 'BLOCKED', 'decision':'WAIT',
                'performed':False, 'attempted':True, 'candidate_id':checked['candidate_id'],
                'nonce_hash':checked['nonce_hash'], 'failures':failures,
                'missing_requirements':checked['missing_requirements'],
                'acquisition':acquisition.public() if acquisition is not None else None,
                'gate_report':checked['gate_report'], 'authorization':'DENY_ALL',
                'note':'No authenticated final acquisition; K3 cannot pass and live analysis remains blocked.'}
