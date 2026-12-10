"""Isolated per-import Real/OTC research. Never emits actionable signals.

Market identity, dataset provenance and broker compatibility are user claims.
No history, calibration or statistics are shared between invocations/markets.
"""
from decimal import Decimal, localcontext
import hashlib
import statistics
import datetime as dt

if __package__:
    from .candle_intelligence import _analyze_csv, VERSION
    from .critical_gates import dual_research_gates, dual_blocking_gates
else:
    from candle_intelligence import _analyze_csv, VERSION
    from critical_gates import dual_research_gates, dual_blocking_gates


class RealMarketResearch:
    engine_id = 'REAL_RESEARCH'
    market_type = 'NORMAL'

    def enrich(self, cycle, prior, period):
        # Only the contiguous NORMAL-claim import in this invocation is used.
        # This is descriptive research, not independently verified real data.
        if __package__:
            from .indicators import technical_snapshot
        else:
            from indicators import technical_snapshot
        bars = []
        window = (prior + [cycle])[-500:]
        for item in window:
            m = item['microstructure']
            bars.append((dt.datetime.fromisoformat(item['timestamp']), *(float(m[k]) for k in ('open','high','low','close'))))
        technical = technical_snapshot(bars, period, bars[-1][0] + dt.timedelta(seconds=period))
        # References are input row indices within this import, not authenticated
        # candle IDs. The contiguous window is reset on any missing/invalid row.
        technical['input_context'] = {'source':'USER_CSV_UNVERIFIED', 'validation':'UNVERIFIED_IMPORT',
            'timestamp_trust':'UNVERIFIED_CSV_CLAIM', 'timeframe_seconds_claim':period,
            'freshness':'HISTORICAL_IMPORT_NOT_LIVE', 'closed_state':'CSV_REPLAY_ASSUMPTION',
            'input_row_refs':[item['row'] for item in window], 'missing_data':'CONTIGUOUS_WINDOW_ONLY',
            'as_of_claim':(bars[-1][0] + dt.timedelta(seconds=period)).isoformat(),
            'calculation_version':'TECHNICAL_SNAPSHOT_1', 'decision':'BLOCK'}
        return {'status': 'UNVERIFIED_IMPORT', 'prior_contiguous_candles': len(prior),
                'technical':technical, 'calibration_status': 'NOT_CALIBRATED', 'direction_candidate': None}


class OtcMarketResearch:
    engine_id = 'OTC_RESEARCH'
    market_type = 'OTC'

    def enrich(self, cycle, prior, period):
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


def candle_walk_forward(cycles, period, train_size=30, test_size=10, min_training=10):
    """Historical experiment only. Fit one of two fixed rules using completed past bars.

    At the *previous* close the rule predicts the next bar's open-to-close sign.
    Test outcomes are inspected only after prediction. An exact next-open fill is
    an optimistic convention, not a realizable execution or a trading signal.
    Every fold fits independently to its prefix; imports stay unverified/BLOCK.
    """
    if (not isinstance(cycles, list) or len(cycles) > 2000 or type(period) is not int or period < 1 or
        any(type(x) is not int or x < 1 for x in (train_size, test_size, min_training))):
        raise ValueError('invalid walk-forward input')
    allowed = ('ANALYZED', 'MISSED', 'INCOMPLETE', 'INVALID')
    if any(not isinstance(c, dict) or c.get('cycle') not in allowed or c.get('decision') != 'BLOCK' for c in cycles):
        raise ValueError('unexpected replay cycle')

    def pair(i):
        if i == 0 or cycles[i - 1]['cycle'] != 'ANALYZED' or cycles[i]['cycle'] != 'ANALYZED':
            return None, 'unavailable_pair'
        previous, current = cycles[i - 1], cycles[i]
        try:
            a = dt.datetime.fromisoformat(previous['timestamp'])
            b = dt.datetime.fromisoformat(current['timestamp'])
            if a.tzinfo is None or b.tzinfo is None or (b - a).total_seconds() != period:
                return None, 'noncontiguous_pair'
            prior = previous['microstructure']['direction']
            realized = current['microstructure']['direction']
            if prior not in ('BULLISH', 'BEARISH', 'NEUTRAL') or realized not in ('BULLISH', 'BEARISH', 'NEUTRAL'):
                raise ValueError('invalid direction')
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise ValueError('malformed analyzed cycle') from exc
        if prior == 'NEUTRAL':
            return None, 'neutral_prior'
        return (prior, realized), None

    def counts():
        return {'eligible': 0, 'correct': 0, 'incorrect': 0, 'draw': 0,
                'unavailable_pair': 0, 'noncontiguous_pair': 0, 'neutral_prior': 0, 'no_model': 0}

    folds = []
    for start in range(train_size, len(cycles), test_size):
        end = min(start + test_size, len(cycles))
        train = counts()
        # No test candle, including its open, participates in model selection.
        for i in range(start):
            item, exclusion = pair(i)
            if exclusion:
                train[exclusion] += 1
            elif item[1] == 'NEUTRAL':
                train['eligible'] += 1; train['draw'] += 1
            else:
                train['eligible'] += 1
                train['correct' if item[0] == item[1] else 'incorrect'] += 1
        decided = train['correct'] + train['incorrect']
        model = ('SAME' if train['correct'] > train['incorrect'] else 'INVERSE') if decided >= min_training and train['correct'] != train['incorrect'] else None
        test = counts()
        for i in range(start, end):
            item, exclusion = pair(i)
            if exclusion:
                test[exclusion] += 1
            elif model is None:
                test['no_model'] += 1
            else:
                test['eligible'] += 1
                if item[1] == 'NEUTRAL':
                    test['draw'] += 1
                else:
                    same = item[0] == item[1]
                    test['correct' if same == (model == 'SAME') else 'incorrect'] += 1
        folds.append({'train_record_indices': [0, start - 1], 'test_record_indices': [start, end - 1],
                      'model': model or 'INSUFFICIENT_OR_TIED_TRAINING',
                      'training_same_rule': train, 'test_hypothetical': test,
                      'test_window_complete': end - start == test_size})
    return {'status': 'EXPERIMENTAL_UNVERIFIED' if folds else 'INSUFFICIENT_SAMPLE',
            'folds': folds, 'minimum_training_decided_pairs': min_training,
            'method': 'Choose SAME or INVERSE prior-candle direction on training prefix; test next candle open-to-close after prior close.',
            'limitations': 'Unverified imported bars and market claims; hypothetical outcomes only. Next-open fill assumes zero latency, spread, fees, slippage and payout. No broker, trade, live signal, accuracy guarantee or profitability claim.'}


def analyze_research_csv(csv_text, asset, market_type, period, as_of=None, *, account_context=None, horizon_seconds=300,
                         context_csv=None, context_period_seconds=None, allow_unknown_research=False):
    if type(allow_unknown_research) is not bool or (account_context == 'UNKNOWN' and not allow_unknown_research):
        raise ValueError('unknown account requires explicitly isolated research')
    if market_type == 'NORMAL':
        engine = RealMarketResearch()
    elif market_type == 'OTC':
        engine = OtcMarketResearch()
    else:
        raise ValueError('MARKET_NOT_VERIFIED')
    with localcontext() as context:
        context.prec = 60
        if account_context is not None and market_type != 'NORMAL':
            raise ValueError('OTC_MARKET_BLOCKED')
        parser_account = None if account_context == 'UNKNOWN' else account_context
        report = _analyze_csv(csv_text, asset, market_type, period, as_of, allow_otc_research=True, account_context=parser_account)
        if (context_csv is None) != (context_period_seconds is None):
            raise ValueError('both context CSV and timeframe are required')
        context_cycles = None
        if context_csv is not None:
            allowed_accounts = ('DEMO','REAL','UNKNOWN') if allow_unknown_research else ('DEMO','REAL')
            if account_context not in allowed_accounts or market_type != 'NORMAL' or context_period_seconds == period:
                raise ValueError('invalid multi-timeframe context scope')
            secondary = _analyze_csv(context_csv, asset, 'NORMAL', context_period_seconds, report['as_of_utc'],
                                     account_context=parser_account)
            # Reject ambiguous streams, including duplicate/reordered or malformed
            # rows. Missing intervals are preserved as missing, never synthesized.
            if report['counts']['INVALID'] or secondary['counts']['INVALID']:
                raise ValueError('invalid multi-timeframe input')
            context_cycles = {c['timestamp']: c for c in secondary['cycles'] if c['cycle'] == 'ANALYZED'}
        prior = []
        for cycle in report['cycles']:
            if cycle['cycle'] != 'ANALYZED':
                prior.clear()
                continue
            # Counts/observations are strictly prior to the present candle.
            cycle['market_research'] = engine.enrich(cycle, prior, period)
            seq_gate = next(g for g in cycle['gates'] if g['id'] == 'SEQUENCE_INTEGRITY')
            inventory = dual_research_gates(sequence_compromised=seq_gate['status'] != 'PASS',
                                             engine=engine.engine_id, market_type=engine.market_type,
                                             candle_timestamp=cycle['timestamp'], pattern_count=len(cycle['patterns']),
                                             calibration_status=cycle['market_research']['calibration_status'],
                                             model_version=VERSION, analysis_revision=cycle['row'])
            cycle['dual_critical_gates'] = inventory
            cycle['dual_blocking_gates'] = dual_blocking_gates(inventory)
            if account_context is not None:
                if __package__:
                    from .early_research import historical_context_hypotheses
                else:
                    from early_research import historical_context_hypotheses
                cycle['context_hypotheses'] = historical_context_hypotheses(cycle, prior[-1] if prior else None)
                if context_cycles is not None:
                    if __package__:
                        from .multi_timeframe_context import compare_closed_bars
                    else:
                        from multi_timeframe_context import compare_closed_bars
                    close_at = dt.datetime.fromisoformat(cycle['timestamp']) + dt.timedelta(seconds=period)
                    epoch = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)
                    start = epoch + dt.timedelta(seconds=((close_at - epoch) // dt.timedelta(seconds=context_period_seconds) - 1) * context_period_seconds)
                    other = context_cycles.get(start.isoformat())
                    def as_row(item):
                        m = item['microstructure']
                        return {'datetime':item['timestamp'], **{k:m[k] for k in ('open','high','low','close')}}
                    identity = {'account_context':account_context, 'asset':asset, 'market_type':'NORMAL'}
                    streams = [dict(identity, period_seconds=period, rows=[as_row(cycle)]),
                               dict(identity, period_seconds=context_period_seconds, rows=[as_row(other)] if other else [])]
                    cycle['context_hypotheses']['multi_timeframe'] = compare_closed_bars(
                        streams, account_context=account_context, asset=asset, as_of=close_at.isoformat(), allow_unknown_research=allow_unknown_research)
            prior.append(cycle)
        report.update({'engine_id': engine.engine_id, 'classification_status': 'REAL_MARKET_UNVERIFIED' if market_type == 'NORMAL' else 'OTC_UNVERIFIED',
                       'calibration_status': 'NOT_CALIBRATED', 'direction_candidate': None,
                       'research_only': True, 'signal': 'BLOCK', 'source_status': 'UNVERIFIED_IMPORT',
                       'walk_forward_research': research_walk_forward(report['cycles']),
                       'candle_walk_forward': candle_walk_forward(report['cycles'], period),
                       'input_utf8_sha256': hashlib.sha256(csv_text.encode('utf-8')).hexdigest(),
                       'limitations': 'User-supplied market/source claims are unverified; isolated import, no real/OTC equivalence, verified outcomes, live signals or profitability evidence.'})
        if account_context is not None:
            if __package__:
                from .early_research import historical_hypotheses
            else:
                from early_research import historical_hypotheses
            report['early_research'] = historical_hypotheses(report['cycles'], asset=asset, account_context=account_context,
                                                             period=period, input_digest=report['input_utf8_sha256'],
                                                             horizon_seconds=horizon_seconds, allow_unknown_research=allow_unknown_research)
            if __package__:
                from .pattern_research_lifecycle import pattern_lifecycles, directional_hypotheses
            else:
                from pattern_research_lifecycle import pattern_lifecycles, directional_hypotheses
            report['pattern_lifecycles'] = pattern_lifecycles(report['cycles'], account=account_context, asset=asset, period=period)
            report['directional_pattern_hypotheses'] = directional_hypotheses(report['cycles'], account=account_context, asset=asset, period=period, allow_unknown_research=allow_unknown_research)
            if __package__:
                from .zone_research_lifecycle import zone_lifecycles
            else:
                from zone_research_lifecycle import zone_lifecycles
            report['zone_lifecycles'] = zone_lifecycles(report['cycles'], account=account_context, asset=asset, period=period)
            if context_cycles is not None:
                if __package__:
                    from .multi_timeframe_lifecycle import disagreement_lifecycles
                else:
                    from multi_timeframe_lifecycle import disagreement_lifecycles
                report['multi_timeframe_disagreements'] = disagreement_lifecycles(
                    report['cycles'], account=account_context, asset=asset, period=period)
        return report
