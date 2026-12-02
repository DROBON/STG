"""WAIT-only observation decision lifecycle; never creates a trading signal.

All methods are called while the enclosing bridge State lock is held. Optional
history receives transitions, not images, prices, account data or outcomes.
"""
import math
import re
import secrets
import sqlite3


class WaitDecisionLifecycle:
    def __init__(self, ttl, history=None):
        if type(ttl) is not int or not 1 <= ttl <= 300:
            raise ValueError('invalid TTL')
        self.ttl, self.history = ttl, history
        self.active = None
        self.history_error = False

    def _record(self, item, at, state, reason):
        if self.history is None:
            return
        event = {'decision_id': item['decision_id'], 'at': at, 'state': state, 'reason': reason,
                 'generation': item['generation'], 'revision': item['revision'], 'asset': item['asset'],
                 'market_type': item['market_type'], 'expires_at': item['expires_at']}
        try:
            self.history.record_decision(event, at)
        except (sqlite3.Error, OSError, ValueError):
            self.history_error = True  # Do not expose raw database exceptions or data.

    def update(self, *, now, generation, revision, asset, market_type, claimed_at, provenance_status):
        if (type(now) not in (int, float) or not math.isfinite(now) or
                type(claimed_at) not in (int, float) or not math.isfinite(claimed_at) or
                type(generation) is not int or generation < 0 or type(revision) is not int or revision < 0 or
                not isinstance(asset, str) or (asset and re.fullmatch(r'[A-Z]{3}/[A-Z]{3,4}', asset) is None) or
                market_type not in ('NORMAL', 'OTC', 'UNKNOWN') or (not asset) != (market_type == 'UNKNOWN') or
                not isinstance(provenance_status, str) or len(provenance_status) > 80):
            raise ValueError('invalid decision input')
        if revision == 0:
            return {'state': 'WAIT', 'reason': 'NO_OBSERVATION', 'decision_id': None, 'expires_at': None}
        current = self.active
        if current is not None:
            if revision < current['revision']:
                raise ValueError('out-of-order decision revision')
            # Observe terminal transitions before a later observation creates a new record.
            if current['state'] == 'WAIT' and now < current['last_checked_at']:
                current['state'], current['reason'] = 'INVALIDATED', 'CLOCK_CHANGED'
                self._record(current, now, 'INVALIDATED', 'CLOCK_CHANGED')
            elif current['state'] == 'WAIT' and now > current['expires_at']:
                current['state'], current['reason'] = 'EXPIRED', 'EVIDENCE_EXPIRED'
                self._record(current, now, 'EXPIRED', 'EVIDENCE_EXPIRED')
            if revision != current['revision']:
                if current['state'] == 'WAIT':
                    reason = ('MARKET_CHANGED' if (current['asset'], current['market_type']) != (asset, market_type)
                              else 'REVISION_CHANGED')
                    current['state'], current['reason'] = 'INVALIDATED', reason
                    self._record(current, now, 'INVALIDATED', reason)
                current = None
            elif current['state'] == 'WAIT' and (generation != current['generation'] or
                    (asset, market_type) != (current['asset'], current['market_type'])):
                current['state'], current['reason'] = 'INVALIDATED', 'MARKET_CHANGED'
                self._record(current, now, 'INVALIDATED', 'MARKET_CHANGED')
        if current is None:
            reason = ('MARKET_UNKNOWN' if not asset else
                      'UNVERIFIED_EVIDENCE' if provenance_status == 'CLIENT_CLAIM' else 'EVIDENCE_UNAVAILABLE')
            # Never extend a claim past its timestamp or pretend a future claim is fresh.
            expiry = min(now + self.ttl, claimed_at + self.ttl) if claimed_at <= now else now
            current = {'decision_id': secrets.token_hex(16), 'state': 'WAIT', 'reason': reason,
                       'generation': generation, 'revision': revision, 'asset': asset,
                       'market_type': market_type, 'created_at': now, 'last_checked_at': now, 'expires_at': expiry}
            self.active = current
            self._record(current, now, 'WAIT', reason)
        if current['state'] == 'WAIT' and now < current['last_checked_at']:
            current['state'], current['reason'] = 'INVALIDATED', 'CLOCK_CHANGED'
            self._record(current, now, 'INVALIDATED', 'CLOCK_CHANGED')
        elif current['state'] == 'WAIT' and now > current['expires_at']:
            current['state'], current['reason'] = 'EXPIRED', 'EVIDENCE_EXPIRED'
            self._record(current, now, 'EXPIRED', 'EVIDENCE_EXPIRED')
        current['last_checked_at'] = max(current['last_checked_at'], now)
        return {key: current[key] for key in ('decision_id', 'state', 'reason', 'generation', 'revision', 'expires_at')}
