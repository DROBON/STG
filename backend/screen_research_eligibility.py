"""Fail-closed eligibility for live screen observations, never a trust issuer.

Imported historical CSV research has a separate, explicitly unverified path.
No screen geometry or OCR estimate is accepted as a time series, verified
history, confirmed pattern, MTF alignment or trading signal.
"""


def screen_research_eligibility(frame_id, association, has_estimate, candidate_series=None, *, estimate_source=None):
    if type(frame_id) is not int or frame_id < 1 or type(has_estimate) is not bool:
        raise ValueError('invalid observation context')
    if estimate_source is None and has_estimate:
        estimate_source = 'USER_SCALE_UNVERIFIED'  # Legacy transport.
    if (has_estimate and estimate_source not in ('USER_SCALE_UNVERIFIED', 'OCR_AXIS_UNVERIFIED')) or (not has_estimate and estimate_source is not None):
        raise ValueError('invalid unverified estimate source')
    associated = (isinstance(association, dict) and association.get('status') == 'UNANCHORED' and
                  association.get('frame_id') == frame_id and association.get('validation') == 'CLIENT_CLAIM')
    series_current = (associated and isinstance(candidate_series, dict) and
                      candidate_series.get('status') == 'UNANCHORED' and candidate_series.get('frame_id') == frame_id and
                      candidate_series.get('segment_id') == association.get('segment_id'))
    return {
        'frame_id': frame_id,
        'source': 'SCREEN_ESTIMATED' if has_estimate else 'GEOMETRY_ONLY',
        'validation': 'UNVERIFIED', 'association': 'CLIENT_CLAIM' if associated else 'UNKNOWN',
        'identity': 'UNKNOWN', 'timeframe': 'UNKNOWN', 'closure': 'UNKNOWN',
        # These describe the current screen path, not a trust issuer or a future
        # positive eligibility API. No client field can upgrade any stage.
        'evidence_stages': {
            'visual_observation': 'CLIENT_CLAIM',
            'parsed_candidate': 'SCHEMA_CHECKED_UNVERIFIED' if has_estimate else 'UNKNOWN',
            'validated_candidate': 'BLOCK', 'independently_supported_candle': 'BLOCK',
            'closed_candle': 'BLOCK', 'research_eligible_candle': 'BLOCK',
            'account_identity': 'UNKNOWN', 'instrument_identity': 'UNKNOWN',
            'market_classification': 'UNVERIFIED_CLAIM', 'timeframe': 'UNKNOWN',
            'market_time': 'UNKNOWN', 'chronology': 'UNKNOWN', 'ohlc_provenance': 'UNKNOWN',
            'closure': 'UNKNOWN', 'feed_freshness': 'UNKNOWN', 'missing_observations': 'UNKNOWN',
        },
        'candidate_validation': {
            'status':'BLOCK', 'reason':'INDEPENDENT_CANDLE_EVIDENCE_UNAVAILABLE',
            'source':'CLIENT_CLAIM', 'identity':'UNKNOWN', 'candle_time':'UNKNOWN',
            'timeframe':'UNKNOWN', 'geometry':'CLIENT_CLAIM' if series_current else 'UNKNOWN',
            'scale': ('OCR_AXIS_CLIENT_CLAIM_UNVERIFIED' if estimate_source == 'OCR_AXIS_UNVERIFIED' else 'USER_CLAIM_UNVERIFIED') if has_estimate else 'UNKNOWN',
            'ohlc':'SCHEMA_CHECKED_UNVERIFIED' if has_estimate else 'UNKNOWN',
            'frame_continuity': ('CONSECUTIVE_CLIENT_CLAIMS' if series_current and association.get('reason') == 'CONSECUTIVE_CLIENT_CLAIMS' else 'UNKNOWN'),
            'freshness':'DELIVERY_AGE_CHECKED_NOT_FEED_FRESHNESS', 'closure':'UNKNOWN',
            'contradictions':'NOT_INDEPENDENTLY_CHECKED', 'missing_candles':'UNKNOWN'},
        'exploratory_shape': 'RESPONSE_ONLY' if has_estimate else 'BLOCK',
        'indicators': {'status':'BLOCK', 'reason':'NO_VALIDATED_CLOSED_CANDLE_SERIES'},
        'pattern_lifecycle': {'status':'BLOCK', 'reason':'NO_VALIDATED_CANDLE_IDENTITY_OR_CLOSURE'},
        'zones': {'status':'BLOCK', 'reason':'NO_VALIDATED_CLOSED_CANDLE_SERIES'},
        'multi_timeframe': {'status':'BLOCK', 'reason':'NO_INDEPENDENT_TIMEFRAME_METADATA'},
        'history': {'status':'BLOCK', 'reason':'UNVERIFIED_SCREEN_OBSERVATION'},
        'decision': 'BLOCK',
    }
