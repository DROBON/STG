"""Isolated per-import Real/OTC research. Never emits actionable signals.

Market identity, dataset provenance and broker compatibility are user claims.
No history, calibration or statistics are shared between invocations/markets.
"""
from decimal import Decimal, localcontext
import statistics

if __package__:
    from .candle_intelligence import _analyze_csv, VERSION
    from .critical_gates import dual_research_gates, dual_blocking_gates
else:
    from candle_intelligence import _analyze_csv, VERSION
    from critical_gates import dual_research_gates, dual_blocking_gates


class RealMarketResearch:
    engine_id = 'REAL_RESEARCH'
    market_type = 'NORMAL'

    def enrich(self, cycle, prior):
        # No externally calibrated real-market model or signal candidates.
        return {'status': 'UNVERIFIED_IMPORT', 'prior_contiguous_candles': len(prior),
                'calibration_status': 'NOT_CALIBRATED', 'direction_candidate': None}


class OtcMarketResearch:
    engine_id = 'OTC_RESEARCH'
    market_type = 'OTC'

    def enrich(self, cycle, prior):
        # Descriptive statistics only; never reuse Real history or infer probabilities.
        recent = prior[-30:]
        ratios = [Decimal(c['microstructure']['body_range_ratio']) for c in recent
                  if c['microstructure']['body_range_ratio'] is not None]
        directions = [c['microstructure']['direction'] for c in recent]
        transitions = sum(a != b for a, b in zip(directions, directions[1:]) if a != 'NEUTRAL' and b != 'NEUTRAL')
        upper = [Decimal(c['microstructure']['upper_range_ratio']) for c in recent if c['microstructure']['upper_range_ratio'] is not None]
        lower = [Decimal(c['microstructure']['lower_range_ratio']) for c in recent if c['microstructure']['lower_range_ratio'] is not None]
        pattern_counts = {}
        for candle in recent:
            for pattern in candle['patterns']:
                name = pattern['name']
                pattern_counts[name] = pattern_counts.get(name, 0) + 1
        return {'status': 'UNVERIFIED_IMPORT', 'prior_contiguous_candles': len(prior),
                'prior_window_candles': len(recent), 'prior_median_body_range_ratio': str(statistics.median(ratios)) if ratios else None,
                'prior_median_upper_wick_ratio': str(statistics.median(upper)) if upper else None,
                'prior_median_lower_wick_ratio': str(statistics.median(lower)) if lower else None,
                'prior_unconfirmed_pattern_counts': pattern_counts,
                'prior_opposing_direction_transitions': transitions,
                'sample_status': 'INSUFFICIENT_SAMPLE' if len(prior) < 30 else 'DESCRIPTIVE_SAMPLE_ONLY',
                'calibration_status': 'NOT_CALIBRATED', 'direction_candidate': None,
                'limitations': 'Descriptive prior bars only, unverified market claim; no model, outcome or probability.'}


def analyze_research_csv(csv_text, asset, market_type, period, as_of=None):
    if market_type == 'NORMAL':
        engine = RealMarketResearch()
    elif market_type == 'OTC':
        engine = OtcMarketResearch()
    else:
        raise ValueError('MARKET_NOT_VERIFIED')
    with localcontext() as context:
        context.prec = 60
        report = _analyze_csv(csv_text, asset, market_type, period, as_of, allow_otc_research=True)
        prior = []
        for cycle in report['cycles']:
            if cycle['cycle'] != 'ANALYZED':
                prior.clear()
                continue
            # Counts/observations are strictly prior to the present candle.
            cycle['market_research'] = engine.enrich(cycle, prior)
            seq_gate = next(g for g in cycle['gates'] if g['id'] == 'SEQUENCE_INTEGRITY')
            inventory = dual_research_gates(sequence_compromised=seq_gate['status'] != 'PASS',
                                             engine=engine.engine_id, market_type=engine.market_type,
                                             candle_timestamp=cycle['timestamp'], pattern_count=len(cycle['patterns']),
                                             calibration_status=cycle['market_research']['calibration_status'],
                                             model_version=VERSION, analysis_revision=cycle['row'])
            cycle['dual_critical_gates'] = inventory
            cycle['dual_blocking_gates'] = dual_blocking_gates(inventory)
            prior.append(cycle)
        report.update({'engine_id': engine.engine_id, 'classification_status': 'REAL_MARKET_UNVERIFIED' if market_type == 'NORMAL' else 'OTC_UNVERIFIED',
                       'calibration_status': 'NOT_CALIBRATED', 'direction_candidate': None,
                       'research_only': True, 'signal': 'BLOCK', 'source_status': 'UNVERIFIED_IMPORT',
                       'limitations': 'User-supplied market/source claims are unverified; isolated import, no real/OTC equivalence, outcomes, live signals or profitability evidence.'})
        return report
