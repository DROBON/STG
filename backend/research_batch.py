"""Deterministic adapter-to-replay bridge, never a live admission path.

Revalidate every field: dataclasses and checksums are not authentication.
External feeds have UNKNOWN account and cannot use account-scoped features.
"""
import csv
import hashlib
import io
import re
from datetime import datetime, timezone, timedelta
from decimal import Decimal

if __package__:
    from .candle_adapters import AdapterBatch, Candle, EvidenceState, MarketScope, _identity
    from .candle_intelligence import price, timestamp
    from .dual_market_research import analyze_research_csv
else:
    from candle_adapters import AdapterBatch, Candle, EvidenceState, MarketScope, _identity
    from candle_intelligence import price, timestamp
    from dual_market_research import analyze_research_csv

KINDS = {'local-csv-v1': ('USER_CSV_UNVERIFIED', ('DEMO', 'REAL')),
         'twelvedata-v1': ('EXTERNAL_PROVIDER_UNVERIFIED', ('UNKNOWN',))}


def validate_batch(batch):
    if not isinstance(batch, AdapterBatch) or not isinstance(batch.scope, MarketScope):
        raise ValueError('invalid research batch')
    scope = batch.scope
    # Reconstruct scope to reject bypassed constructors and mutable subclasses.
    if type(scope) is not MarketScope or MarketScope(scope.asset, scope.market_type, scope.period_seconds, scope.account_context) != scope:
        raise ValueError('invalid scope')
    if (batch.provider_id not in KINDS or batch.source_kind != KINDS[batch.provider_id][0] or
        scope.account_context not in KINDS[batch.provider_id][1] or batch.state is not EvidenceState.VALIDATED or
        batch.eligibility is not EvidenceState.BLOCKED or batch.issues or batch.error is not None or
        not isinstance(batch.source_reference, str) or not re.fullmatch(r'sha256:[0-9a-f]{64}', batch.source_reference) or
        type(batch.candles) is not tuple or not 1 <= len(batch.candles) <= 500):
        raise ValueError('unsupported or invalid research batch')
    if (not isinstance(batch.retrieved_at, datetime) or batch.retrieved_at.tzinfo is None or
        batch.retrieved_at.utcoffset() != timedelta(0)):
        raise ValueError('invalid retrieval time')
    expected = ('USER_PROVIDED_NOT_VERIFIED', 'NOT_LIVE', 'IMPORTED_CLOSURE_UNVERIFIED') if batch.provider_id == 'local-csv-v1' else (
        'ENTITLEMENT_NOT_VERIFIED', 'DELIVERY_ONLY_UNVERIFIED', 'PROVIDER_CLOSURE_NOT_VERIFIED')
    if (batch.authorization, batch.feed_freshness) != expected[:2]:
        raise ValueError('invalid provenance claims')
    previous = None
    for candle in batch.candles:
        if (type(candle) is not Candle or candle.scope != scope or candle.provider_id != batch.provider_id or
            candle.source_kind != batch.source_kind or candle.source_reference != batch.source_reference or
            candle.retrieved_at != batch.retrieved_at or candle.validation is not EvidenceState.VALIDATED or
            candle.eligibility is not EvidenceState.BLOCKED or candle.authorization != expected[0] or
            candle.freshness != expected[1] or candle.closure != expected[2]):
            raise ValueError('candle scope or provenance mismatch')
        t = candle.start_utc
        if (not isinstance(t, datetime) or t.tzinfo is None or t.utcoffset() != timedelta(0) or t.microsecond or
            t.timestamp() % scope.period_seconds or t + timedelta(seconds=scope.period_seconds) > batch.retrieved_at or
            (previous is not None and (t - previous).total_seconds() != scope.period_seconds)):
            raise ValueError('invalid candle sequence')
        values = (candle.open, candle.high, candle.low, candle.close)
        if any(type(v) is not Decimal for v in values): raise ValueError('decimal OHLC required')
        op, hi, lo, close = (price(str(v)) for v in values)
        if hi < max(op, lo, close) or lo > min(op, hi, close): raise ValueError('invalid OHLC')
        identity_reference = batch.source_reference if batch.provider_id == 'local-csv-v1' else 'twelvedata-v1'
        if candle.candle_id != _identity(batch.provider_id, batch.source_kind, scope, t, identity_reference):
            raise ValueError('invalid candle identity')
        previous = t
    if batch.provider_id == 'twelvedata-v1' and not 0 <= (batch.retrieved_at - previous).total_seconds() - scope.period_seconds <= 2 * scope.period_seconds:
        raise ValueError('stale external batch')
    return batch


def canonical_csv(batch):
    validate_batch(batch)
    out = io.StringIO(newline='')
    writer = csv.writer(out, lineterminator='\n')
    writer.writerow(['datetime','open','high','low','close'])
    for c in batch.candles:
        writer.writerow([c.start_utc.isoformat(), str(c.open), str(c.high), str(c.low), str(c.close)])
    return out.getvalue()


def replay_batch(batch, *, context=None, horizon_seconds=300, as_of=None):
    """Replay immutable validated claims using the existing historical engine."""
    text = canonical_csv(batch)
    scope = batch.scope
    secondary = None
    if context is not None:
        secondary = canonical_csv(context)
        s = context.scope
        if (s.asset != scope.asset or s.market_type != scope.market_type or s.account_context != scope.account_context or
            s.period_seconds == scope.period_seconds or context.provider_id != batch.provider_id or
            context.source_kind != batch.source_kind):
            raise ValueError('context source or scope mismatch')
    cutoff = timestamp(as_of) if as_of is not None else batch.retrieved_at
    if cutoff > batch.retrieved_at or cutoff < batch.candles[-1].start_utc + timedelta(seconds=scope.period_seconds):
        raise ValueError('replay cutoff outside completed primary dataset')
    if context is not None and cutoff < context.candles[-1].start_utc + timedelta(seconds=context.scope.period_seconds):
        raise ValueError('replay cutoff outside completed context dataset')
    account = scope.account_context
    result = analyze_research_csv(text, scope.asset, scope.market_type, scope.period_seconds,
        cutoff.isoformat(), account_context=account, horizon_seconds=horizon_seconds,
        context_csv=secondary, context_period_seconds=context.scope.period_seconds if context else None,
        allow_unknown_research=(account == 'UNKNOWN'))
    source = batch.source_kind
    if source == 'EXTERNAL_PROVIDER_UNVERIFIED':
        result['source_status'] = 'EXTERNAL_PROVIDER_UNVERIFIED'
        result['limitations'] = 'External provider claims unverified; UNKNOWN account, no broker equivalence or live signals.'
        # Existing indicator engine was designed for CSV. Make its provenance explicit.
        for cycle in result['cycles']:
            if cycle.get('cycle') == 'ANALYZED':
                cycle['market_research']['status'] = 'UNVERIFIED_EXTERNAL_RESEARCH'
                context_claim = cycle['market_research']['technical']['input_context']
                context_claim.update({'source':source, 'validation':'UNVERIFIED_EXTERNAL_RESEARCH',
                    'timestamp_trust':'UNVERIFIED_PROVIDER_TIME', 'freshness':'DELIVERY_ONLY_UNVERIFIED',
                    'closed_state':'PROVIDER_CLOSURE_NOT_VERIFIED'})
        early = result.get('early_research', {})
        for hypothesis in early.get('records', []):
            hypothesis['classification'] = 'HYPOTHETICAL_UNVERIFIED_EXTERNAL'
            hypothesis['evidence']['reference_source'] = source
            if hypothesis['outcome'].get('reason') == 'IMPORTED_CLOSE_TO_CLOSE_NO_COSTS':
                hypothesis['outcome']['reason'] = 'EXTERNAL_RESEARCH_CLOSE_TO_CLOSE_NO_COSTS'
            for event in hypothesis.get('events', []):
                if event.get('reason') == 'HORIZON_REACHED_IN_IMPORT': event['reason'] = 'HORIZON_REACHED_IN_EXTERNAL_REPLAY'
    result['account_context'] = scope.account_context
    result['account_verification'] = 'UNKNOWN' if account == 'UNKNOWN' else 'USER_CLAIM_UNVERIFIED'
    result['adapter_provenance'] = {'provider_id': batch.provider_id, 'source_kind': source,
        'source_reference': batch.source_reference, 'retrieved_at': batch.retrieved_at.isoformat(), 'replay_as_of':cutoff.isoformat(),
        'replay_csv_sha256': hashlib.sha256(text.encode()).hexdigest(),
        'calculation': 'EXISTING_HISTORICAL_RESEARCH_ENGINE_V1', 'eligibility':'BLOCKED',
        'source_row_references': [{'replay_row': i+2, 'source_record': i+1, 'candle_id':c.candle_id} for i,c in enumerate(batch.candles)],
        'note':'Ordinal source records, not authenticated exchange identities; hash does not verify source or permission.'}
    if context is not None:
        result['adapter_provenance']['context_source_reference'] = context.source_reference
    return result


def compare_batches(first, second):
    """Compare two same-scope research datasets, never broker equivalence."""
    validate_batch(first); validate_batch(second)
    if first.scope != second.scope: raise ValueError('scope mismatch')
    a = {c.start_utc: c for c in first.candles}; b = {c.start_utc: c for c in second.candles}
    overlap = sorted(a.keys() & b.keys())
    differing = [t.isoformat() for t in overlap if any(getattr(a[t], k) != getattr(b[t], k) for k in ('open','high','low','close'))]
    return {'classification':'UNVERIFIED_RESEARCH_COMPARISON', 'decision':'BLOCK',
            'left_reference':first.source_reference, 'right_reference':second.source_reference,
            'overlap':len(overlap), 'left_only':len(a.keys()-b.keys()), 'right_only':len(b.keys()-a.keys()),
            'different_ohlc':differing, 'note':'Comparison does not authenticate either dataset or establish broker equivalence.'}
