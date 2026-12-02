"""All fixtures synthetic; they are not performance or broker evidence."""
import datetime as dt
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from backend.dual_market_research import analyze_research_csv, research_walk_forward, candle_walk_forward
from backend.critical_gates import DUAL_GATE_IDS, dual_blocking_gates
from backend.candle_intelligence import analyze_csv


def dataset(n=5, *, kind='OTC', gap=None):
    base = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
    rows = ['datetime,open,high,low,close,asset,market_type,timeframe_seconds']
    for i in range(n):
        minute = i + (1 if gap is not None and i >= gap else 0)
        rows.append(f'{(base + dt.timedelta(minutes=minute)).isoformat()},1,1.5,.5,{"1.2" if i % 2 else ".8"},EUR/USD,{kind},60')
    return '\n'.join(rows) + '\n'


def run(csv, kind):
    return analyze_research_csv(csv, 'EUR/USD', kind, 60, '2026-01-02T00:00:00Z')


class DualResearchTests(unittest.TestCase):
    def test_otc_and_real_are_separate_unverified_and_never_publish(self):
        otc = run(dataset(), 'OTC'); real = run(dataset(kind='NORMAL'), 'NORMAL')
        self.assertEqual(otc['engine_id'], 'OTC_RESEARCH'); self.assertEqual(real['engine_id'], 'REAL_RESEARCH')
        self.assertEqual(real['classification_status'], 'REAL_MARKET_UNVERIFIED')
        self.assertEqual(otc['classification_status'], 'OTC_UNVERIFIED')
        self.assertEqual(otc['cycles'][-1]['market_research']['prior_contiguous_candles'], 4)
        self.assertEqual(otc['cycles'][-1]['market_research']['sample_status'], 'INSUFFICIENT_SAMPLE')
        self.assertIsNotNone(otc['cycles'][-1]['market_research']['prior_median_upper_wick_ratio'])
        self.assertIsInstance(otc['cycles'][-1]['market_research']['prior_unconfirmed_pattern_counts'], dict)
        self.assertNotIn('prior_median_body_range_ratio', real['cycles'][-1]['market_research'])
        self.assertNotIn('prior_median_upper_wick_ratio', real['cycles'][-1]['market_research'])
        for result in (otc, real):
            self.assertEqual(result['source_status'], 'UNVERIFIED_IMPORT')
            self.assertEqual(result['signal'], 'BLOCK'); self.assertIsNone(result['direction_candidate'])
            self.assertEqual(result['calibration_status'], 'NOT_CALIBRATED')
            gates = result['cycles'][-1]['dual_critical_gates']
            self.assertEqual([g['id'] for g in gates], list(DUAL_GATE_IDS)); self.assertEqual(len(gates), 28)
            self.assertIn('FINAL_RESCAN', dual_blocking_gates(gates))
            self.assertIn('MARKET_CLASSIFICATION', dual_blocking_gates(gates))
            self.assertIn('CANDLE_INTEGRITY', dual_blocking_gates(gates))
            self.assertIn('ENGINE_MATCH', dual_blocking_gates(gates))
            self.assertIn('MISSING_DATA', dual_blocking_gates(gates))
        with self.assertRaisesRegex(ValueError, 'OTC_MARKET_BLOCKED'):
            analyze_csv(dataset(), 'EUR/USD', 'OTC', 60, '2026-01-02T00:00:00Z')

    def test_personal_account_claim_rejects_mismatched_csv_rows_and_otc(self):
        rows = dataset(5, kind='NORMAL').replace('timeframe_seconds', 'timeframe_seconds,account_context')
        lines = rows.splitlines()
        rows = '\n'.join([lines[0]] + [line + (',REAL' if i == 2 else ',DEMO') for i, line in enumerate(lines[1:])])
        with self.assertRaisesRegex(ValueError, 'conflicting or malformed'):
            analyze_research_csv(rows, 'EUR/USD', 'NORMAL', 60, '2026-01-02T00:00:00Z', account_context='DEMO')
        mixed_otc = dataset(5, kind='NORMAL').replace(',NORMAL,60', ',OTC,60', 1)
        with self.assertRaisesRegex(ValueError, 'conflicting or malformed'):
            analyze_research_csv(mixed_otc, 'EUR/USD', 'NORMAL', 60, '2026-01-02T00:00:00Z', account_context='DEMO')
        with self.assertRaises(ValueError):
            analyze_research_csv(dataset(), 'EUR/USD', 'OTC', 60, '2026-01-02T00:00:00Z', account_context='DEMO')
        with self.assertRaises(ValueError):
            analyze_research_csv(rows, 'EUR/USD', 'NORMAL', 60, '2026-01-02T00:00:00Z', account_context='UNKNOWN')
        with self.assertRaises(ValueError):
            analyze_research_csv(rows, 'USD/MXN', 'NORMAL', 60, '2026-01-02T00:00:00Z', account_context='DEMO')
        with self.assertRaises(ValueError):
            analyze_research_csv(rows, 'EUR/USD', 'NORMAL', 120, '2026-01-02T00:00:00Z', account_context='DEMO')

    def test_interleaved_legacy_otc_cannot_contaminate_personal_replay(self):
        normal = dataset(40, kind='NORMAL')
        before = analyze_research_csv(normal, 'EUR/USD', 'NORMAL', 60, '2026-01-02T00:00:00Z', account_context='REAL')
        otc = run(dataset(40), 'OTC')
        self.assertEqual(otc['signal'], 'BLOCK')
        after = analyze_research_csv(normal, 'EUR/USD', 'NORMAL', 60, '2026-01-02T00:00:00Z', account_context='REAL')
        self.assertEqual(before, after)
        self.assertTrue(all(c.get('market_research', {}).get('status') != 'OTC_UNVERIFIED' for c in after['cycles']))
        with self.assertRaises(ValueError):
            analyze_research_csv(dataset(40), 'EUR/USD', 'NORMAL', 60, '2026-01-02T00:00:00Z', account_context='REAL')

    def test_real_technical_history_is_causal_and_never_uses_otc_engine(self):
        short = run(dataset(35, kind='NORMAL'), 'NORMAL')
        longer = run(dataset(40, kind='NORMAL'), 'NORMAL')
        self.assertEqual(short['cycles'], longer['cycles'][:35])
        technical = short['cycles'][-1]['market_research']['technical']
        self.assertEqual(technical['bars'], 35)
        self.assertEqual(technical['signal'], 'BLOCK')
        self.assertEqual(technical['calibration_status'], 'NOT_CALIBRATED')
        provenance = technical['input_context']
        self.assertEqual((provenance['source'], provenance['validation'], provenance['timestamp_trust']),
                         ('USER_CSV_UNVERIFIED', 'UNVERIFIED_IMPORT', 'UNVERIFIED_CSV_CLAIM'))
        self.assertEqual((provenance['freshness'], provenance['closed_state'], provenance['decision']),
                         ('HISTORICAL_IMPORT_NOT_LIVE', 'CSV_REPLAY_ASSUMPTION', 'BLOCK'))
        self.assertEqual(provenance['input_row_refs'], [c['row'] for c in short['cycles']])
        self.assertEqual(provenance['timeframe_seconds_claim'], 60)
        self.assertIsNotNone(technical['ema_20'])
        self.assertIsNotNone(technical['macd'])
        self.assertIsNone(technical['ema_50'])
        otc = run(dataset(35), 'OTC')
        self.assertNotIn('technical', otc['cycles'][-1]['market_research'])
        gap = run(dataset(35, kind='NORMAL', gap=30), 'NORMAL')
        self.assertEqual(gap['cycles'][-1]['market_research']['technical']['bars'], 5)
        self.assertIsNone(gap['cycles'][-1]['market_research']['technical']['ema_9'])

    def test_pattern_followup_keeps_market_replays_isolated_and_blocked(self):
        rows = ('datetime,open,high,low,close\n'
                '2026-01-01T00:00:00Z,1.2,1.3,.9,1.0\n'
                '2026-01-01T00:01:00Z,.95,1.4,.9,1.3\n'
                '2026-01-01T00:02:00Z,1.3,1.6,1.2,1.5\n')
        real = run(rows, 'NORMAL'); otc = run(rows, 'OTC')
        for result, expected in ((real, 'REAL_RESEARCH'), (otc, 'OTC_RESEARCH')):
            self.assertEqual(result['engine_id'], expected)
            followup = next(x for x in result['cycles'][-1]['pattern_followup'] if x['pattern'] == 'BULLISH_ENGULFING')
            self.assertEqual(followup['state'], 'FOLLOW_THROUGH_SHAPE')
            self.assertFalse(followup['directional_signal'])
            self.assertEqual(result['calibration_status'], 'NOT_CALIBRATED')
            self.assertEqual(result['signal'], 'BLOCK')
        real['cycles'][-1]['pattern_followup'].clear()
        self.assertNotEqual(otc['cycles'][-1]['pattern_followup'], [])
        self.assertNotEqual(run(rows, 'NORMAL')['cycles'][-1]['pattern_followup'], [])

    def test_mismatch_and_unknown_do_not_enter_either_engine(self):
        mismatch = run(dataset(kind='NORMAL'), 'OTC')
        self.assertEqual(mismatch['counts']['INVALID'], 5)
        self.assertEqual(mismatch['counts']['ANALYZED'], 0)
        self.assertEqual(mismatch['signal'], 'BLOCK')
        with self.assertRaises(ValueError): run(dataset(), 'UNKNOWN')

    def test_gap_resets_otc_window_and_no_future_leakage(self):
        full = run(dataset(n=8), 'OTC')['cycles']
        partial = run(dataset(n=5), 'OTC')['cycles']
        self.assertEqual(full[:5], partial)
        gap = run(dataset(n=8, gap=4), 'OTC')['cycles']
        self.assertEqual(gap[4]['cycle'], 'MISSED')
        self.assertEqual(gap[5]['market_research']['prior_contiguous_candles'], 0)
        gates = {x['id']:x['status'] for x in gap[5]['dual_critical_gates']}
        self.assertEqual(gates['MISSING_DATA'], 'FAIL')

    def test_descriptive_sample_never_implies_calibration(self):
        result = run(dataset(32), 'OTC')
        research = result['cycles'][-1]['market_research']
        self.assertEqual(research['sample_status'], 'DESCRIPTIVE_SAMPLE_ONLY')
        self.assertEqual(research['calibration_status'], 'NOT_CALIBRATED')
        self.assertIsNone(research['direction_candidate'])

    def test_walk_forward_research_is_causal_partition_not_performance(self):
        earlier = run(dataset(50), 'OTC')
        later = run(dataset(60), 'OTC')
        walk = earlier['walk_forward_research']
        self.assertEqual(walk['status'], 'PARTITION_ONLY')
        self.assertEqual(walk['signal_backtest'], 'NOT_IMPLEMENTED')
        self.assertEqual(walk['verified_outcomes'], 0)
        self.assertEqual(walk['folds'][0]['train_record_indices'], [0, 29])
        self.assertEqual(walk['folds'][0]['test_record_indices'], [30, 39])
        self.assertEqual(walk['folds'][:2], later['walk_forward_research']['folds'][:2])
        self.assertEqual(walk['folds'][0]['blocked_records'], 10)
        self.assertEqual(sum(walk['folds'][0]['counts'].values()), 10)
        self.assertEqual(run(dataset(4), 'OTC')['walk_forward_research']['status'], 'INSUFFICIENT_SAMPLE')
        self.assertEqual(run(dataset(50, kind='NORMAL'), 'NORMAL')['engine_id'], 'REAL_RESEARCH')
        with self.assertRaises(ValueError): research_walk_forward([{'cycle':'ANALYZED', 'decision':'CALL'}], 1, 1)

    def test_candle_walk_forward_fits_only_prior_prefix_and_accounts_for_tests(self):
        short = run(dataset(50), 'OTC')
        extended = run(dataset(70), 'OTC')
        wf = short['candle_walk_forward']
        self.assertEqual(wf['status'], 'EXPERIMENTAL_UNVERIFIED')
        self.assertEqual(wf['folds'][:2], extended['candle_walk_forward']['folds'][:2])
        fold = wf['folds'][0]
        self.assertEqual(fold['train_record_indices'], [0, 29])
        self.assertEqual(fold['test_record_indices'], [30, 39])
        self.assertEqual(fold['model'], 'INVERSE')
        self.assertEqual(fold['training_same_rule']['incorrect'], 29)
        self.assertEqual(fold['test_hypothetical']['correct'], 10)
        self.assertEqual(sum(fold['test_hypothetical'][k] for k in ('eligible', 'unavailable_pair', 'noncontiguous_pair', 'neutral_prior', 'no_model')), 10)
        # Future closes can change outcomes but cannot change the selected model.
        changed = dataset(50).splitlines()
        changed[32] = changed[32].replace('1.2', '.8')
        newfold = run('\n'.join(changed) + '\n', 'OTC')['candle_walk_forward']['folds'][0]
        self.assertEqual(fold['training_same_rule'], newfold['training_same_rule'])
        self.assertEqual(fold['model'], newfold['model'])
        self.assertNotEqual(fold['test_hypothetical'], newfold['test_hypothetical'])
        self.assertEqual(short['signal'], 'BLOCK')
        self.assertEqual(len(short['input_utf8_sha256']), 64)
        self.assertNotEqual(short['input_utf8_sha256'], run('\n'.join(changed) + '\n', 'OTC')['input_utf8_sha256'])

    def test_candle_walk_forward_exclusions_and_market_isolation(self):
        gap = run(dataset(50, gap=32), 'OTC')['candle_walk_forward']['folds'][0]['test_hypothetical']
        self.assertGreater(gap['unavailable_pair'], 0)
        self.assertEqual(sum(gap[k] for k in ('eligible', 'unavailable_pair', 'noncontiguous_pair', 'neutral_prior', 'no_model')), 10)
        insufficient = candle_walk_forward(run(dataset(8), 'OTC')['cycles'], 60, 3, 2, 10)
        self.assertEqual(insufficient['folds'][0]['model'], 'INSUFFICIENT_OR_TIED_TRAINING')
        self.assertEqual(insufficient['folds'][0]['test_hypothetical']['no_model'], 2)
        self.assertEqual(run(dataset(50, kind='NORMAL'), 'NORMAL')['candle_walk_forward']['folds'],
                         run(dataset(50, kind='OTC'), 'OTC')['candle_walk_forward']['folds'])  # identical independent input, no shared state
        with self.assertRaises(ValueError):
            candle_walk_forward([{'cycle':'ANALYZED', 'decision':'CALL'}], 60)

    def test_candle_walk_forward_neutral_missing_tie_and_noncontiguous(self):
        cycles = run(dataset(15), 'OTC')['cycles']
        cycles[1]['microstructure']['direction'] = 'NEUTRAL'
        cycles[4] = {'cycle': 'INVALID', 'decision': 'BLOCK'}
        cycles[8]['timestamp'] = '2026-01-01T00:20:00+00:00'
        fold = candle_walk_forward(cycles, 60, 10, 5, 20)['folds'][0]
        train = fold['training_same_rule']
        self.assertGreater(train['draw'], 0)
        self.assertGreater(train['neutral_prior'], 0)
        self.assertGreater(train['unavailable_pair'], 0)
        self.assertGreater(train['noncontiguous_pair'], 0)
        self.assertEqual(sum(train[k] for k in ('eligible', 'unavailable_pair', 'noncontiguous_pair', 'neutral_prior', 'no_model')), 10)
        self.assertEqual(fold['model'], 'INSUFFICIENT_OR_TIED_TRAINING')
        # Exactly tied direction outcomes also select no model even with sufficient sample.
        tied = run(dataset(12), 'OTC')['cycles']
        for i in range(12):
            tied[i]['microstructure']['direction'] = ('BULLISH' if i % 4 in (0, 1, 3) else 'BEARISH')
        result = candle_walk_forward(tied, 60, 9, 3, 2)['folds'][0]
        self.assertEqual(result['training_same_rule']['correct'], result['training_same_rule']['incorrect'])
        self.assertEqual(result['model'], 'INSUFFICIENT_OR_TIED_TRAINING')

    def test_gate_evidence_is_timestamped_and_never_verifies_import(self):
        report = run(dataset(1), 'OTC')
        cycle = report['cycles'][0]
        gates = {g['id']:g for g in cycle['dual_critical_gates']}
        self.assertEqual(len(gates), 28)
        self.assertTrue(all(g['timestamp'] == cycle['timestamp'] and g['timestamp_kind'] == 'UNVERIFIED_CANDLE_TIME' for g in gates.values()))
        self.assertTrue(all(g['severity'] == 'BLOCKING' and g['evidence'] and g['description'] for g in gates.values()))
        self.assertTrue(all(g['source_frame_id'] is None and g['source_candle_ref']['row'] == cycle['row'] and g['required_condition'] for g in gates.values()))
        self.assertEqual(gates['OTC_CALIBRATION']['status'], 'FAIL')
        self.assertEqual(gates['OTC_CALIBRATION']['actual'], 'NOT_CALIBRATED')
        self.assertEqual(gates['PATTERN_EVIDENCE']['actual'], len(cycle['patterns']))
        self.assertEqual(gates['CANDLE_INTEGRITY']['status'], 'UNKNOWN')
        self.assertEqual(gates['FINAL_RESCAN']['status'], 'UNKNOWN')
        self.assertEqual(report['signal'], 'BLOCK')

    def test_no_pattern_and_no_calibration_are_evaluated_as_blocking(self):
        csv = 'datetime,open,high,low,close\n2026-01-01T00:00:00Z,1,1.3,.9,1.25\n'
        otc = run(csv, 'OTC')
        gates = {g['id']: g for g in otc['cycles'][0]['dual_critical_gates']}
        self.assertEqual(gates['PATTERN_EVIDENCE']['actual'], 0)
        self.assertEqual(gates['PATTERN_EVIDENCE']['status'], 'FAIL')
        self.assertEqual(gates['OTC_CALIBRATION']['status'], 'FAIL')
        real = run(csv, 'NORMAL')
        real_gates = {g['id']: g for g in real['cycles'][0]['dual_critical_gates']}
        self.assertEqual(real_gates['OTC_CALIBRATION']['status'], 'UNKNOWN')
        self.assertIn('OTC_CALIBRATION', real['cycles'][0]['dual_blocking_gates'])

    def test_cli_requires_explicit_otc_research_switch(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'candles.csv'
            path.write_text(dataset(2), encoding='utf-8')
            args = [sys.executable, 'backend/candle_replay.py', str(path), '--asset', 'EUR/USD', '--market-type', 'OTC', '--period-seconds', '60', '--as-of', '2026-01-02T00:00:00Z', '--account-context', 'DEMO']
            legacy = subprocess.run(args, capture_output=True, text=True)
            self.assertNotEqual(legacy.returncode, 0)
            self.assertNotEqual(subprocess.run(args + ['--dual-market-research'], capture_output=True, text=True).returncode, 0)
            path.write_text(dataset(5, kind='NORMAL'))
            args[args.index('OTC')] = 'NORMAL'
            result = subprocess.run(args + ['--dual-market-research'], capture_output=True, text=True, check=True)
            self.assertEqual(json.loads(result.stdout)['engine_id'], 'REAL_RESEARCH')
            self.assertEqual(json.loads(result.stdout)['account_context'], 'DEMO')
            self.assertEqual(json.loads(result.stdout)['signal'], 'BLOCK')

    def test_dual_gate_parser_fails_closed(self):
        gates = run(dataset(1), 'OTC')['cycles'][0]['dual_critical_gates']
        for status in ('FAIL', 'UNKNOWN', 'NOT_APPLICABLE'):
            gates[0]['status'] = status
            self.assertIn(gates[0]['id'], dual_blocking_gates(gates))
        for invalid in (gates[:-1], gates[:-1] + [gates[0]], gates[:-1] + [{'id': [], 'status':'PASS', 'critical':True}]):
            with self.assertRaises(ValueError): dual_blocking_gates(invalid)


if __name__ == '__main__': unittest.main()
