"""Synthetic gate checks; not evidence of a verified live system."""
import unittest
from backend.critical_gates import GATE_IDS, blocking_gates, historical_gates
from backend.candle_intelligence import analyze_csv


class GateInventoryTests(unittest.TestCase):
    def test_import_has_all_23_and_unknown_blocks(self):
        gates = historical_gates(sequence_compromised=False)
        self.assertEqual(len(GATE_IDS), 23)
        self.assertEqual([g['id'] for g in gates], list(GATE_IDS))
        statuses = {g['id']: g['status'] for g in gates}
        self.assertEqual(statuses['CANDLE_INTEGRITY'], 'PASS')
        self.assertEqual(statuses['NORMAL_MARKET'], 'UNKNOWN')
        self.assertEqual(statuses['FINAL_SCREEN_RESCAN'], 'UNKNOWN')
        self.assertIn('NORMAL_MARKET', blocking_gates(gates))
        result = analyze_csv('datetime,open,high,low,close\n2026-01-01T00:00:00Z,1,2,.5,1.5\n', 'EUR/USD', 'NORMAL', 60, '2026-01-02T00:00:00Z')
        self.assertEqual(result['cycles'][0]['critical_gate_inventory'], gates)
        self.assertEqual(result['signal'], 'BLOCK')

    def test_na_fail_and_unknown_all_block(self):
        gates = historical_gates(sequence_compromised=True)
        self.assertIn('MISSING_CANDLES', blocking_gates(gates))
        gates[0]['status'] = 'NOT_APPLICABLE'
        self.assertIn('MARKET_IDENTITY', blocking_gates(gates))
        for status in ('FAIL', 'UNKNOWN'):
            gates[0]['status'] = status
            self.assertIn('MARKET_IDENTITY', blocking_gates(gates))

    def test_missing_duplicate_or_malformed_gate_is_rejected(self):
        gates = historical_gates(sequence_compromised=False)
        for invalid in (gates[:-1], gates[:-1] + [gates[0]], [*gates[:-1], {'id': [], 'status': 'PASS', 'critical': True}],
                        [*gates[:-1], {'id': GATE_IDS[-1], 'status': [], 'critical': True}]):
            with self.subTest(invalid=invalid[-1]):
                with self.assertRaises(ValueError): blocking_gates(invalid)


if __name__ == '__main__': unittest.main()
