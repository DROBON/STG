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


def research_walk_forward(cycles, train_size=30, test_size=10):
    """Expanding index-ordered research partitions, no fitting, trading or outcome claims.

    Every record (including invalid/gap/incomplete) occupies a position. This does
    not repair timestamps or certify data; it merely partitions an already causal
    replay. Test windows count BLOCK records, never directional wins/losses.
    """
    if not isinstance(cycles, list) or len(cycles) > 2000 or type(train_size) is not int or type(test_size) is not int or train_size < 1 or test_size < 1:
        raise ValueError('invalid research partition')
    if any(not isinstance(c, dict) or c.get('decision') != 'BLOCK' or c.get('cycle') not in ('ANALYZED', 'MISSED', 'INCOMPLETE', 'INVALID') for c in cycles):
        raise ValueError('unexpected replay cycle')
    folds = []
    for start in range(train_size, len(cycles), test_size):
        end = min(start + test_size, len(cycles))
        window = cycles[start:end]
        counts = {kind: sum(c.get('cycle') == kind for c in window) for kind in ('ANALYZED', 'MISSED', 'INCOMPLETE', 'INVALID')}
        if sum(counts.values()) != len(window) or any(c.get('decision') != 'BLOCK' for c in window):
            raise ValueError('unexpected replay cycle')
        folds.append({'train_record_indices': [0, start - 1], 'test_record_indices': [start, end - 1],
                      'training_records': start, 'test_records': len(window), 'counts': counts,
                      'blocked_records': len(window), 'verified_outcomes': 0})
    return {'status': 'PARTITION_ONLY' if folds else 'INSUFFICIENT_SAMPLE', 'folds': folds,
            'signal_backtest': 'NOT_IMPLEMENTED', 'verified_outcomes': 0,
            'note': 'Input-order partitions of unverified research only; no fitting, actual signals, outcome accuracy or profitability.'}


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
                       'walk_forward_research': research_walk_forward(report['cycles']),
                       'limitations': 'User-supplied market/source claims are unverified; isolated import, no real/OTC equivalence, outcomes, live signals or profitability evidence.'})
        return report
