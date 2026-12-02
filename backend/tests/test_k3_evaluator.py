import unittest
from dataclasses import replace
from backend.critical_gates import DUAL_GATE_IDS
from backend.gate_evaluation import Evidence
from backend.k3_evaluator import Candidate, K3Evaluator, MISSING

class Clock:
    mono = 50.0
    wall = 1000.0

class K3Tests(unittest.TestCase):
    def setUp(self):
        self.clock=Clock()
        self.e = K3Evaluator(monotonic=lambda:self.clock.mono, wall_clock=lambda:self.clock.wall)
        self.c = Candidate('candidate','EUR/USD','NORMAL','DEMO',60,'bar-1','UP',3)

    def envelope(self):
        return {**self.c.__dict__, 'acquired_at':self.clock.wall, 'closure':'CLOSED',
                'evidence':{k:Evidence({},self.clock.wall,'VERIFIED','FAKE') for k in DUAL_GATE_IDS}}

    def test_all_forged_gates_blocked_with_complete_inventory(self):
        nonce=self.e.issue(self.c)
        result=self.e.evaluate(nonce,self.c,self.envelope())
        self.assertEqual(result['status'],'BLOCKED')
        self.assertEqual(result['decision'],'WAIT')
        self.assertEqual(set(result['missing_requirements']),set(MISSING))
        self.assertEqual(len(result['gate_report']['gates']),28)
        self.assertEqual(set(result['gate_report']['blocking_gates']),set(DUAL_GATE_IDS))
        result['status']='PASS'
        self.assertEqual(self.e.audit()[0]['status'],'BLOCKED')
        again=self.e.evaluate(nonce,self.c,self.envelope())
        self.assertEqual(again['status'],'FAIL')
        self.assertIn('UNKNOWN_OR_REUSED_NONCE',again['failures'])

    def test_mismatch_expiry_clock_change_and_attempt_burn(self):
        for new in [replace(self.c,asset='GBP/USD'),replace(self.c,account_context='REAL'),replace(self.c,revision=4),replace(self.c,candle_id='other')]:
            nonce=self.e.issue(self.c)
            self.assertIn('CANDIDATE_SCOPE_OR_REVISION_MISMATCH',self.e.evaluate(nonce,new,self.envelope())['failures'])
        nonce=self.e.issue(self.c); envelope=self.envelope(); envelope['candle_id']='other'
        self.assertIn('ENVELOPE_BINDING_MISMATCH',self.e.evaluate(nonce,self.c,envelope)['failures'])
        nonce=self.e.issue(self.c); envelope=self.envelope(); envelope['acquired_at']-=20
        self.assertIn('FINAL_ACQUISITION_STALE_OR_INVALID',self.e.evaluate(nonce,self.c,envelope)['failures'])
        nonce=self.e.issue(self.c); self.clock.mono+=16; self.clock.wall+=16
        self.assertIn('NONCE_EXPIRED_OR_CLOCK_CHANGED',self.e.evaluate(nonce,self.c,self.envelope())['failures'])
        nonce=self.e.issue(self.c); self.clock.wall-=3
        self.assertIn('NONCE_EXPIRED_OR_CLOCK_CHANGED',self.e.evaluate(nonce,self.c,self.envelope())['failures'])
        nonce=self.e.issue(self.c); self.e.evaluate(nonce,self.c,None)
        self.assertIn('UNKNOWN_OR_REUSED_NONCE',self.e.evaluate(nonce,self.c,self.envelope())['failures'])

    def test_claims_rechecked_but_never_pass(self):
        env = self.envelope()
        env['evidence']['PATTERN_EVIDENCE'] = Evidence({'pattern_count':3},self.clock.wall,'VERIFIED','FORGED')
        nonce = self.e.issue(self.c)
        result = self.e.evaluate(nonce,self.c,env)
        gate = next(g for g in result['gate_report']['gates'] if g['id']=='PATTERN_EVIDENCE')
        self.assertEqual((result['status'],gate['status']),('BLOCKED','UNKNOWN'))
        env['evidence']['PATTERN_EVIDENCE'] = Evidence({'pattern_count':0},self.clock.wall,'VERIFIED','FORGED')
        result = self.e.evaluate(self.e.issue(self.c),self.c,env)
        self.assertEqual(result['status'],'FAIL')
        self.assertIn('GATE_CONTRADICTION',result['failures'])

    def test_nonce_consumed_once_under_concurrent_attempts(self):
        from concurrent.futures import ThreadPoolExecutor
        nonce = self.e.issue(self.c)
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: self.e.evaluate(nonce,self.c,self.envelope()), range(8)))
        self.assertEqual(sum(r['status']=='BLOCKED' for r in results),1)
        self.assertEqual(sum('UNKNOWN_OR_REUSED_NONCE' in r['failures'] for r in results),7)

    def test_restart_no_ticket_and_no_policy_override(self):
        nonce=self.e.issue(self.c)
        restarted=K3Evaluator(monotonic=lambda:self.clock.mono,wall_clock=lambda:self.clock.wall)
        result=restarted.evaluate(nonce,self.c,self.envelope())
        self.assertEqual(result['status'],'FAIL')
        self.assertIn('LIVE_ADMISSION_DENY_ALL',result['missing_requirements'])
