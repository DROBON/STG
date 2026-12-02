"""Fail-closed eligibility for live screen observations, never a trust issuer.

Imported historical CSV research has a separate, explicitly unverified path.
No screen geometry or OCR estimate is accepted as a time series, verified
history, confirmed pattern, MTF alignment or trading signal.
"""


def screen_research_eligibility(frame_id, association, has_estimate):
    if type(frame_id) is not int or frame_id < 1 or type(has_estimate) is not bool:
        raise ValueError('invalid observation context')
    associated = (isinstance(association, dict) and association.get('status') == 'UNANCHORED' and
                  association.get('frame_id') == frame_id and association.get('validation') == 'CLIENT_CLAIM')
    return {
        'frame_id': frame_id,
        'source': 'SCREEN_ESTIMATED' if has_estimate else 'GEOMETRY_ONLY',
        'validation': 'UNVERIFIED', 'association': 'CLIENT_CLAIM' if associated else 'UNKNOWN',
        'identity': 'UNKNOWN', 'timeframe': 'UNKNOWN', 'closure': 'UNKNOWN',
        'exploratory_shape': 'RESPONSE_ONLY' if has_estimate else 'BLOCK',
        'indicators': {'status':'BLOCK', 'reason':'NO_VALIDATED_CLOSED_CANDLE_SERIES'},
        'pattern_lifecycle': {'status':'BLOCK', 'reason':'NO_VALIDATED_CANDLE_IDENTITY_OR_CLOSURE'},
        'zones': {'status':'BLOCK', 'reason':'NO_VALIDATED_CLOSED_CANDLE_SERIES'},
        'multi_timeframe': {'status':'BLOCK', 'reason':'NO_INDEPENDENT_TIMEFRAME_METADATA'},
        'history': {'status':'BLOCK', 'reason':'UNVERIFIED_SCREEN_OBSERVATION'},
        'decision': 'BLOCK',
    }
