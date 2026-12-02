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

# Versioned separately from the legacy 23-gate replay contract.
DUAL_GATE_IDS = (
    'TARGET_APP_CHART', 'PAIR_VERIFIED', 'TIMEFRAME_VERIFIED', 'MARKET_CLASSIFICATION',
    'ENGINE_MATCH', 'SOURCE_QUALITY', 'DATA_FRESHNESS', 'SCREEN_CURRENT',
    'EXTRACTION_QUALITY', 'CANDLE_INTEGRITY', 'MISSING_DATA', 'SOURCE_SCREEN_CONFLICT',
    'PATTERN_EVIDENCE', 'PATTERN_CONFIRMATION', 'STRUCTURE', 'REGIME',
    'SUPPORT_RESISTANCE_RISK', 'REJECTION_BREAKOUT', 'DIRECTIONAL_CONFLICT',
    'OPPOSING_ZONE_RISK', 'ENTRY_TIMING', 'SIGNAL_FRESHNESS', 'FINAL_RESCAN',
    'FINAL_PRICE_CANDLE_REVALIDATION', 'INVALIDATION', 'EXPIRY_TIMEFRAME',
    'OTC_CALIBRATION', 'MODEL_ANALYSIS_REVISION',
)


def dual_research_gates(*, sequence_compromised, engine, market_type, candle_timestamp=None,
                        pattern_count=None, calibration_status=None, model_version=None, analysis_revision=None):
    """Evaluate only evidence actually available in this unverified historical import.

    A candle timestamp is an imported claim, not a live observation time. No user
    supplied value can promote market, screen, source or final rescan to PASS.
    """
    if not isinstance(sequence_compromised, bool) or (engine, market_type) not in (('REAL_RESEARCH', 'NORMAL'), ('OTC_RESEARCH', 'OTC')):
        raise ValueError('market/engine mismatch')
    if pattern_count is not None and (type(pattern_count) is not int or pattern_count < 0):
        raise ValueError('invalid pattern count')
    if candle_timestamp is not None and (not isinstance(candle_timestamp, str) or len(candle_timestamp) > 40):
        raise ValueError('invalid candle timestamp')
    known = {
        'ENGINE_MATCH': ('UNKNOWN', 'Engine matches the unverified claim; actual market classification is not verified', engine),
        'CANDLE_INTEGRITY': ('UNKNOWN', 'OHLC relationships pass syntactic checks but source and candle are unverified', 'STRUCTURALLY_VALID_IMPORT'),
        'MISSING_DATA': ('FAIL' if sequence_compromised else 'UNKNOWN', 'Continuity outside submitted rows and market calendar are unknown', 'GAP_OR_INVALID' if sequence_compromised else 'NO_GAP_WITHIN_INPUT'),
        'PATTERN_EVIDENCE': ('FAIL' if pattern_count == 0 else 'UNKNOWN', 'No shape detected' if pattern_count == 0 else 'Detected shapes are unverified and unconfirmed', pattern_count),
        'OTC_CALIBRATION': ('FAIL' if market_type == 'OTC' and calibration_status == 'NOT_CALIBRATED' else 'UNKNOWN', 'OTC model has not been calibrated' if market_type == 'OTC' and calibration_status == 'NOT_CALIBRATED' else 'Calibration applicability not established', calibration_status),
        'MODEL_ANALYSIS_REVISION': ('UNKNOWN', 'Imported row and engine version do not establish a generation-bound live analysis revision', {'model_version': model_version, 'row': analysis_revision}),
    }
    gates = []
    for key in DUAL_GATE_IDS:
        status, reason, actual = known.get(key, ('UNKNOWN', 'Not established by this unverified research import', None))
        applicable = 'YES' if key in {'ENGINE_MATCH', 'CANDLE_INTEGRITY', 'MISSING_DATA', 'PATTERN_EVIDENCE', 'MODEL_ANALYSIS_REVISION'} or (key == 'OTC_CALIBRATION' and market_type == 'OTC') else 'UNKNOWN'
        gates.append({'id': key, 'description': key.replace('_', ' ').lower(), 'status': status, 'critical': True,
                      'severity': 'BLOCKING', 'applicable': applicable, 'actual': actual, 'evidence': reason,
                      'required_condition': 'Independently established ' + key.replace('_', ' ').lower(),
                      'source_frame_id': None, 'source_candle_ref': {'row': analysis_revision, 'claimed_time': candle_timestamp},
                      'timestamp': candle_timestamp, 'timestamp_kind': 'UNVERIFIED_CANDLE_TIME', 'reason': reason})
    return gates


def dual_blocking_gates(gates):
    """Strictly reject missing, duplicate, malformed or non-PASS critical gates."""
    if not isinstance(gates, list) or len(gates) != len(DUAL_GATE_IDS):
        raise ValueError('incomplete dual gate inventory')
    seen, blocked = set(), []
    for gate in gates:
        if not isinstance(gate, dict) or not isinstance(gate.get('id'), str) or gate['id'] not in DUAL_GATE_IDS or gate['id'] in seen:
            raise ValueError('invalid gate identity')
        if gate.get('critical') is not True or not isinstance(gate.get('status'), str) or gate['status'] not in STATUSES:
            raise ValueError('invalid critical gate status')
        seen.add(gate['id'])
        if gate['status'] != 'PASS':
            blocked.append(gate['id'])
    return blocked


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
