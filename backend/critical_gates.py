"""Fail-closed gate inventory for unverified historical observations.

This is not a signal publisher. A PASS here describes only the named local
check; it cannot establish broker identity, provenance, live freshness, or
final revalidation. Critical NOT_APPLICABLE is also blocking by default.
"""
from types import MappingProxyType

GATE_IDS = (
    'MARKET_IDENTITY', 'NORMAL_MARKET', 'OTC_EXCLUSION', 'DATA_AVAILABILITY',
    'DATA_FRESHNESS', 'SCREEN_OBSERVATION', 'CANDLE_INTEGRITY', 'REQUIRED_CANDLES',
    'MISSING_CANDLES', 'DATA_CONFLICT', 'PATTERN_VALIDATION', 'PATTERN_CONFIRMATION',
    'STRUCTURE_VALIDATION', 'REGIME_SUITABILITY', 'SUPPORT_RESISTANCE_RISK',
    'REJECTION_BREAKOUT', 'DIRECTIONAL_CONFLICT', 'TIMING_VALIDATION',
    'ENTRY_WINDOW', 'SIGNAL_FRESHNESS', 'FINAL_SCREEN_RESCAN',
    'FINAL_PRICE_CANDLE_REVALIDATION', 'SIGNAL_INVALIDATION',
)
STATUSES = frozenset(('PASS', 'FAIL', 'UNKNOWN', 'NOT_APPLICABLE'))


def historical_gates(*, sequence_compromised):
    """Inventory only: validate imported OHLC and gaps, never self-certify live checks."""
    if not isinstance(sequence_compromised, bool):
        raise ValueError('invalid sequence state')
    known = MappingProxyType({'CANDLE_INTEGRITY': ('PASS', 'Imported row passed OHLC validation'),
                              'MISSING_CANDLES': ('FAIL' if sequence_compromised else 'PASS',
                                                  'Only continuity within submitted rows is checked')})
    return [{'id': key, 'status': known.get(key, ('UNKNOWN', 'Not established by unverified historical input'))[0],
             'critical': True, 'reason': known.get(key, ('UNKNOWN', 'Not established by unverified historical input'))[1]}
            for key in GATE_IDS]


def blocking_gates(gates):
    """Return non-PASS critical IDs; malformed/duplicate/incomplete input cannot pass."""
    if not isinstance(gates, list) or len(gates) != len(GATE_IDS):
        raise ValueError('incomplete gate inventory')
    seen = set()
    blocked = []
    for gate in gates:
        if not isinstance(gate, dict) or not isinstance(gate.get('id'), str) or gate['id'] not in GATE_IDS or gate['id'] in seen:
            raise ValueError('invalid gate identity')
        if gate.get('critical') is not True or not isinstance(gate.get('status'), str) or gate['status'] not in STATUSES:
            raise ValueError('invalid critical gate status')
        seen.add(gate['id'])
        if gate['status'] != 'PASS':
            blocked.append(gate['id'])
    return blocked
