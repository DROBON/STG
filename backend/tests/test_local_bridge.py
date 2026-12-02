import datetime as dt
import http.client
import json
import os
from pathlib import Path
import ssl
import socket
import sqlite3
import subprocess
import tempfile
import threading
import time
import unittest
from urllib.parse import urlencode
from unittest.mock import patch, Mock
from http.server import ThreadingHTTPServer

from backend.local_bridge import LocalServer, State, TTL, MAX_CLIENTS

ROOT = Path(__file__).resolve().parents[2]


def event(asset='EUR/USD', kind='NORMAL', when=None, **extra):
    stamp = dt.datetime.fromtimestamp(time.time() if when is None else when, dt.timezone.utc).isoformat()
    return {'asset': asset, 'market_type': kind, 'timestamp': stamp, 'confidence': 0.75,
            'source': 'ACCESSIBILITY', 'quotex_foreground': True, 'status': 'DETECTED', **extra}


class StateTests(unittest.TestCase):
    def test_server_worker_limit_and_exception_release(self):
        server = LocalServer(('127.0.0.1', 0), b'x' * 32)
        self.addCleanup(server.server_close)
        with patch.object(ThreadingHTTPServer, 'process_request') as spawn, patch.object(server, 'shutdown_request') as close:
            for _ in range(MAX_CLIENTS): server.process_request(None, ('127.0.0.1', 1))
            self.assertEqual(spawn.call_count, MAX_CLIENTS)
            server.process_request(None, ('127.0.0.1', 1)); close.assert_called_once_with(None)
            with patch.object(ThreadingHTTPServer, 'process_request_thread'):
                server.process_request_thread(None, ('127.0.0.1', 1))
            server.process_request(None, ('127.0.0.1', 1)); self.assertEqual(spawn.call_count, MAX_CLIENTS + 1)
            # Release one slot, fail thread start, and verify the slot is returned.
            with patch.object(ThreadingHTTPServer, 'process_request_thread'):
                server.process_request_thread(None, ('127.0.0.1', 1))
            spawn.side_effect = RuntimeError('cannot start worker')
            with self.assertRaises(RuntimeError): server.process_request(None, ('127.0.0.1', 1))
            spawn.side_effect = None
            server.process_request(None, ('127.0.0.1', 1))
            self.assertEqual(spawn.call_count, MAX_CLIENTS + 3)

    def test_switch_is_wait_and_generation_changes(self):
        state = State(); now = time.time()
        first = state.update(event(when=now), now)
        second = state.update(event('GBP/USD', when=now + 1), now + 1)
        self.assertEqual(first['state'], 'WAIT')
        self.assertEqual(second['detection']['asset'], 'GBP/USD')
        self.assertGreater(second['generation'], first['generation'])
        self.assertEqual(second['price']['status'], 'UNAVAILABLE')
        self.assertFalse(second['data_status']['connected'])

    def test_otc_and_unknown_fail_closed(self):
        state = State(); now = time.time()
        otc = state.update(event(kind='OTC', when=now), now)
        self.assertIn('SIGNALS DISABLED', otc['reason'])
        self.assertEqual(otc['signal'], 'WAIT')
        missing_type = state.update(event(kind='UNKNOWN', when=now + 1), now + 1)
        self.assertEqual(missing_type['detection']['status'], 'UNKNOWN')
        self.assertEqual(missing_type['detection']['asset'], '')

    def test_normal_to_otc_and_ambiguous_observation_clear(self):
        state = State(); now = time.time()
        normal = state.update(event(when=now), now)
        otc = state.update(event(kind='OTC', when=now + 1), now + 1)
        self.assertGreater(otc['generation'], normal['generation'])
        self.assertEqual(otc['detection']['market_type'], 'OTC')
        self.assertEqual(otc['signal'], 'WAIT')
        ambiguous = event('EUR/USD', when=now + 2)
        ambiguous['status'] = 'AMBIGUOUS'
        unknown = state.update(ambiguous, now + 2)
        self.assertGreater(unknown['generation'], otc['generation'])
        self.assertEqual(unknown['detection']['asset'], '')
        self.assertEqual(unknown['signal'], 'WAIT')

    def test_inflight_work_rejected_for_switch_otc_and_aba(self):
        state = State(); now = time.time()
        state.update(event(when=now), now)
        original = state.capture_observation(now)
        self.assertTrue(state.observation_is_current(original, now))
        state.update(event('GBP/USD', when=now + 1), now + 1)
        self.assertFalse(state.observation_is_current(original, now + 1))
        state.update(event(when=now + 2), now + 2)
        self.assertFalse(state.observation_is_current(original, now + 2))
        new = state.capture_observation(now + 2)
        state.update(event(kind='OTC', when=now + 3), now + 3)
        self.assertFalse(state.observation_is_current(new, now + 3))
        self.assertEqual(state.status(now + 3)['signal'], 'WAIT')

    def test_expiry_recovery_invalidates_previous_work_even_for_same_pair(self):
        state = State(); now = time.time()
        state.update(event(when=now), now)
        old = state.capture_observation(now)
        self.assertFalse(state.observation_is_current(old, now + TTL + 1))
        state.update(event(when=now + TTL + 2), now + TTL + 2)
        self.assertFalse(state.observation_is_current(old, now + TTL + 2))
        self.assertTrue(state.observation_is_current(state.capture_observation(now + TTL + 2), now + TTL + 2))

    def test_same_market_refresh_invalidates_old_observation_and_rejected_event_does_not(self):
        state = State(); now = time.time()
        state.update(event(when=now), now)
        old = state.capture_observation(now)
        state.update(event(when=now + 1), now + 1)
        self.assertFalse(state.observation_is_current(old, now + 1))
        latest = state.capture_observation(now + 1)
        self.assertTrue(state.observation_is_current(latest, now + 1))
        with self.assertRaises(ValueError):
            state.update(event(when=now - 1), now + 1)
        self.assertTrue(state.observation_is_current(latest, now + 1))
        # Even a duplicate accepted observation cannot authorize old async work.
        state.update(event(when=now + 1), now + 1)
        self.assertFalse(state.observation_is_current(latest, now + 1))
        self.assertEqual(state.status(now + 1)['signal'], 'WAIT')

    def test_concurrent_same_market_refresh_rejects_delayed_observation(self):
        state = State(); now = time.time()
        state.update(event(when=now), now)
        captured = state.capture_observation(now)
        ready = threading.Event(); refreshed = threading.Event(); result = []
        def delayed_check():
            ready.set()
            if refreshed.wait(2):
                result.append(state.observation_is_current(captured, now + 1))
        thread = threading.Thread(target=delayed_check)
        thread.start()
        self.assertTrue(ready.wait(2))
        state.update(event(when=now + 1), now + 1)
        refreshed.set(); thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(result, [False])
        self.assertEqual(state.status(now + 1)['signal'], 'WAIT')

    def test_observation_from_different_state_never_matches(self):
        first, second = State(), State(); now = time.time()
        first.update(event(when=now), now)
        second.update(event(when=now), now)
        self.assertFalse(second.observation_is_current(first.capture_observation(now), now))

    def test_equal_timestamp_conflict_clears_and_cannot_restore_market(self):
        state = State(); now = time.time()
        state.update(event(when=now), now)
        old = state.capture_observation(now)
        result = state.update(event('GBP/USD', when=now), now)
        self.assertEqual(result['detection']['asset'], '')
        self.assertEqual(result['signal'], 'WAIT')
        self.assertFalse(state.observation_is_current(old, now))
        result = state.update(event(when=now), now)
        self.assertEqual(result['detection']['asset'], '')
        self.assertEqual(result['signal'], 'WAIT')

    def test_background_and_stale_clear(self):
        state = State(); now = time.time()
        state.update(event(when=now), now)
        self.assertEqual(state.status(now + TTL + 1)['detection']['status'], 'STALE')
        background = event(when=now + 1); background.update(quotex_foreground=False, status='QUOTEX_BACKGROUND')
        self.assertEqual(state.update(background, now + 1)['detection']['asset'], '')

    def test_future_and_out_of_order_do_not_poison_watermark(self):
        state = State(); now = time.time()
        with self.assertRaises(ValueError): state.update(event(when=now + 1000), now)
        state.update(event(when=now), now)
        with self.assertRaises(ValueError): state.update(event('GBP/USD', when=now - 1), now)
        self.assertEqual(state.status(now)['detection']['asset'], 'EUR/USD')
        self.assertEqual(state.update(event('GBP/USD', when=now + 1), now + 1)['detection']['asset'], 'GBP/USD')

    def test_scanner_state_is_unverified_expiring_and_conflicts_clear_market(self):
        state = State(); now = time.time()
        seen = event(when=now); seen['scan_status'] = 'HEADER_OBSERVED_UNVERIFIED'
        status = state.update(seen, now)
        self.assertEqual(status['scanner']['status'], 'HEADER_OBSERVED_UNVERIFIED')
        self.assertEqual(status['scanner']['verification'], 'UNVERIFIED')
        self.assertEqual(state.status(now + TTL + 1)['scanner']['status'], 'STALE')
        conflict = event(when=now + 1); conflict['scan_status'] = 'SCREEN_LOCKED'
        status = state.update(conflict, now + 1)
        self.assertEqual(status['detection']['asset'], '')
        self.assertEqual(status['scanner']['status'], 'SCREEN_LOCKED')
        self.assertEqual(status['signal'], 'WAIT')
        invalid = event(when=now + 2); invalid['scan_status'] = 'LIVE_VERIFIED'
        with self.assertRaises(ValueError): state.update(invalid, now + 2)

    def test_legacy_scanner_reports_unreported_not_live(self):
        state = State(); now = time.time()
        status = state.update(event(when=now), now)
        self.assertEqual(status['scanner']['status'], 'UNREPORTED')
        self.assertEqual(status['scanner']['verification'], 'UNVERIFIED')
        self.assertEqual(status['signal'], 'WAIT')

    def test_invalid_confidence_and_source_rejected(self):
        state = State(); now = time.time()
        for bad in [float('nan'), float('inf'), -1, 1.1, True, None]:
            e = event(when=now); e['confidence'] = bad
            with self.assertRaises(ValueError): state.update(e, now)
        e = event(when=now); e['source'] = 'OCR'
        with self.assertRaises(ValueError): state.update(e, now)


class TlsIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.config = Path(cls.tmp.name) / 'config'
        env = os.environ.copy(); env['STG_PHONE_DIR'] = str(cls.config)
        cls.setup_output = subprocess.check_output(['sh', str(ROOT / 'backend/setup_phone.sh')], env=env, text=True)
        cls.token = (cls.config / 'token').read_text().strip()
        cls.server = LocalServer(('127.0.0.1', 0), cls.token.encode())
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cls.config / 'cert.pem', cls.config / 'key.pem')
        cls.server.socket = context.wrap_socket(cls.server.socket, server_side=True, do_handshake_on_connect=False)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True); cls.thread.start()
        cls.client_context = ssl.create_default_context(cafile=str(cls.config / 'cert.pem'))

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown(); cls.server.server_close(); cls.thread.join(); cls.tmp.cleanup()

    def call(self, method, path, payload=None, token=None, origin=None, context=None):
        connection = http.client.HTTPSConnection('127.0.0.1', self.server.server_port,
                                                 context=context or self.client_context, timeout=3)
        headers = {'X-Local-Token': self.token if token is None else token}
        if origin is not None: headers['Origin'] = origin
        body = None if payload is None else json.dumps(payload).encode()
        connection.request(method, path, body, headers)
        response = connection.getresponse(); status = response.status; data = json.loads(response.read()); connection.close()
        return status, data

    def raw_call(self, method, path, body=None, headers=None):
        connection = http.client.HTTPSConnection('127.0.0.1', self.server.server_port, context=self.client_context, timeout=3)
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        result = (response.status, dict(response.getheaders()), response.read())
        connection.close()
        return result

    def login(self):
        origin = f'https://127.0.0.1:{self.server.server_port}'
        return self.raw_call('POST', '/dashboard/login', urlencode({'token': self.token}),
                             {'Origin': origin, 'Content-Type': 'application/x-www-form-urlencoded'})

    def test_zone_https_replay_history_recovery_and_otc_boundary(self):
        with self.server.session_lock: self.server.login_attempts.clear()  # independent fixture, not a production bypass
        from backend.zone_history import ZoneHistory
        from backend.tests.test_zone_history import csv_data
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'zones.sqlite3'
            self.server.zone_history = ZoneHistory(path)
            self.addCleanup(setattr, self.server, 'zone_history', None)
            self.assertEqual(self.raw_call('GET', '/api/dashboard/zone-history?account_context=DEMO')[0], 401)
            _, headers, _ = self.login(); cookie = headers['Set-Cookie'].split(';', 1)[0]
            auth = {'Cookie':cookie, 'Origin':f'https://127.0.0.1:{self.server.server_port}', 'Content-Type':'application/json'}
            payload = {'csv':csv_data(6), 'asset':'EUR/USD', 'market_type':'NORMAL', 'period_seconds':60, 'account_context':'DEMO'}
            code, _, raw = self.raw_call('POST', '/api/dashboard/market-research', json.dumps(payload), auth)
            self.assertEqual((code,json.loads(raw)['research']['zone_history_status']), (200,'RECORDED'))
            self.server.zone_history = ZoneHistory(path)
            self.assertEqual(len(self.call('GET', '/api/zone-history?account_context=DEMO')[1]['zones']), 2)
            self.assertEqual(self.call('GET', '/api/zone-history?account_context=REAL')[1]['zones'], [])
            self.assertEqual(self.call('GET', '/api/zone-history')[0], 400)
            payload['csv'] = csv_data()
            code, _, raw = self.raw_call('POST', '/api/dashboard/market-research', json.dumps(payload), auth)
            self.assertEqual((code,json.loads(raw)['research']['zone_history_status']), (200,'RECORDED'))
            self.assertTrue(all(r['status'] == 'INVALIDATED' for r in self.call('GET', '/api/zone-history?account_context=DEMO')[1]['zones']))
            payload['csv'] = csv_data(6).replace('NORMAL,DEMO', 'OTC,DEMO', 1)
            self.assertEqual(self.raw_call('POST', '/api/dashboard/market-research', json.dumps(payload), auth)[0], 400)
            self.assertEqual(self.server.state.status()['signal'], 'WAIT')

    def test_pattern_https_replay_history_recovery_and_scope(self):
        with self.server.session_lock: self.server.login_attempts.clear()
        from backend.pattern_history import PatternHistory
        from backend.tests.test_pattern_history import data
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'patterns.sqlite3'
            self.server.pattern_history = PatternHistory(path)
            self.addCleanup(setattr, self.server, 'pattern_history', None)
            self.assertEqual(self.raw_call('GET', '/api/dashboard/pattern-history?account_context=DEMO')[0], 401)
            _, headers, _ = self.login(); cookie = headers['Set-Cookie'].split(';', 1)[0]
            auth = {'Cookie':cookie, 'Origin':f'https://127.0.0.1:{self.server.server_port}', 'Content-Type':'application/json'}
            payload = {'csv':data(2), 'asset':'EUR/USD', 'market_type':'NORMAL', 'period_seconds':60, 'account_context':'DEMO'}
            code, _, raw = self.raw_call('POST', '/api/dashboard/market-research', json.dumps(payload), auth)
            self.assertEqual((code,json.loads(raw)['research']['pattern_history_status']), (200,'RECORDED'))
            self.server.pattern_history = PatternHistory(path)
            self.assertGreater(len(self.call('GET', '/api/pattern-history?account_context=DEMO')[1]['patterns']), 0)
            self.assertEqual(self.call('GET', '/api/pattern-history?account_context=REAL')[1]['patterns'], [])
            self.assertEqual(self.call('GET', '/api/pattern-history')[0], 400)
            payload['csv'] = data(8)
            code, _, raw = self.raw_call('POST', '/api/dashboard/market-research', json.dumps(payload), auth)
            self.assertEqual((code,json.loads(raw)['research']['pattern_history_status']), (200,'RECORDED'))
            self.assertTrue(any(r['status'] == 'EXPIRED' for r in self.call('GET', '/api/pattern-history?account_context=DEMO')[1]['patterns']))
            payload['csv'] = data(2).replace('NORMAL,DEMO', 'OTC,DEMO', 1)
            self.assertEqual(self.raw_call('POST', '/api/dashboard/market-research', json.dumps(payload), auth)[0], 400)
            self.assertEqual(self.server.state.status()['signal'], 'WAIT')

    def test_multi_timeframe_https_history_recovery_and_otc_boundary(self):
        with self.server.session_lock: self.server.login_attempts.clear()
        from backend.multi_timeframe_history import MultiTimeframeHistory
        from backend.tests.test_multi_timeframe_replay import PRIMARY, SECOND
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'mtf.sqlite3'
            self.server.mtf_history = MultiTimeframeHistory(path)
            self.addCleanup(setattr, self.server, 'mtf_history', None)
            self.assertEqual(self.raw_call('GET', '/api/dashboard/mtf-history?account_context=DEMO')[0], 401)
            self.assertEqual(self.call('GET', '/api/mtf-history?account_context=DEMO', token='bad')[0], 401)
            _, headers, _ = self.login(); cookie = headers['Set-Cookie'].split(';', 1)[0]
            auth = {'Cookie':cookie, 'Origin':f'https://127.0.0.1:{self.server.server_port}', 'Content-Type':'application/json'}
            payload = {'csv':PRIMARY, 'asset':'EUR/USD', 'market_type':'NORMAL', 'period_seconds':60,
                       'account_context':'DEMO', 'context_csv':SECOND, 'context_period_seconds':300}
            code, _, raw = self.raw_call('POST', '/api/dashboard/market-research', json.dumps(payload), auth)
            self.assertEqual(code, 200)
            result = json.loads(raw)['research']
            self.assertEqual((result['signal'], result['mtf_history_status']), ('BLOCK','RECORDED'))
            self.assertEqual(result['cycles'][0]['context_hypotheses']['multi_timeframe']['status'], 'AGREE')
            self.server.mtf_history = MultiTimeframeHistory(path)
            self.assertEqual(len(self.call('GET', '/api/mtf-history?account_context=DEMO')[1]['snapshots']), 3)
            self.assertEqual(self.call('GET', '/api/mtf-history?account_context=REAL')[1]['snapshots'], [])
            self.assertEqual(self.call('GET', '/api/mtf-history')[0], 400)
            self.assertEqual(self.call('GET', '/api/mtf-history?account_context=DEMO&account_context=REAL')[0], 400)
            code, _, raw = self.raw_call('POST', '/api/dashboard/market-research', json.dumps(payload), auth)
            self.assertEqual((code, json.loads(raw)['research']['mtf_history_status']), (200,'ALREADY_RECORDED'))
            payload['context_csv'] = SECOND.replace('NORMAL,DEMO', 'OTC,DEMO', 1)
            self.assertEqual(self.raw_call('POST', '/api/dashboard/market-research', json.dumps(payload), auth)[0], 400)
            self.assertEqual(len(self.call('GET', '/api/mtf-history?account_context=DEMO')[1]['snapshots']), 3)
            self.assertEqual(self.server.state.status()['signal'], 'WAIT')

    def test_research_outcome_history_opt_in_authentication_and_isolation(self):
        from backend.detection_history import ResearchOutcomeHistory
        from backend.tests.test_dual_market_research import dataset
        with tempfile.TemporaryDirectory() as directory:
            self.server.outcome_history = ResearchOutcomeHistory(Path(directory) / 'outcomes.sqlite3')
            self.addCleanup(setattr, self.server, 'outcome_history', None)
            self.assertEqual(self.call('GET', '/api/outcomes', token='bad')[0], 401)
            self.assertEqual(self.raw_call('GET', '/api/dashboard/outcomes')[0], 401)
            _, headers, _ = self.login(); cookie = headers['Set-Cookie'].split(';', 1)[0]
            origin = f'https://127.0.0.1:{self.server.server_port}'
            auth = {'Cookie':cookie, 'Origin':origin, 'Content-Type':'application/json'}
            payload = {'csv':dataset(50, kind='NORMAL'), 'asset':'EUR/USD', 'market_type':'NORMAL', 'period_seconds':60, 'account_context':'DEMO'}
            before = self.server.state.status()
            status, _, raw = self.raw_call('POST', '/api/dashboard/market-research', json.dumps(payload), auth)
            self.assertEqual(status, 200)
            research = json.loads(raw)['research']
            self.assertEqual(research['signal'], 'BLOCK')
            self.assertEqual(research['outcome_history_status'], 'RECORDED_HYPOTHETICAL_ONLY')
            status, response = self.call('GET', '/api/outcomes?category=HYPOTHETICAL_BACKTEST')
            self.assertEqual(status, 200); self.assertTrue(response['enabled'])
            self.assertEqual(response['outcomes'], [])  # no context means UNKNOWN, not all accounts
            response = self.call('GET', '/api/outcomes?category=HYPOTHETICAL_BACKTEST&account_context=DEMO')[1]
            self.assertEqual(len(response['outcomes']), 2)
            self.assertTrue(all(r['classification'] == 'HYPOTHETICAL_BACKTEST' and not r['broker_outcome'] and r['account_context'] == 'DEMO' for r in response['outcomes']))
            self.assertEqual(len(self.call('GET', '/api/outcomes?category=HYPOTHETICAL_BACKTEST&account_context=DEMO')[1]['outcomes']), 2)
            self.assertEqual(self.call('GET', '/api/outcomes?category=HYPOTHETICAL_BACKTEST&account_context=REAL')[1]['outcomes'], [])
            self.assertEqual(self.call('GET', '/api/outcomes?account_context=UNKNOWN')[1]['outcomes'], [])
            self.assertEqual(self.call('GET', '/api/outcomes?account_context=BAD')[0], 400)
            self.assertEqual(self.call('GET', '/api/outcomes?account_context=DEMO&account_context=REAL')[0], 400)
            mixed = {**payload, 'csv':payload['csv'].replace(',NORMAL,60', ',OTC,60', 1)}
            self.assertEqual(self.raw_call('POST', '/api/dashboard/market-research', json.dumps(mixed), auth)[0], 400)
            self.assertEqual(len(self.call('GET', '/api/outcomes?account_context=DEMO')[1]['outcomes']), 2)
            payload['account_context'] = 'REAL'
            self.assertEqual(self.raw_call('POST', '/api/dashboard/market-research', json.dumps(payload), auth)[0], 200)
            self.assertEqual(len(self.call('GET', '/api/outcomes?category=HYPOTHETICAL_BACKTEST&account_context=REAL')[1]['outcomes']), 2)
            self.assertEqual(len(self.call('GET', '/api/outcomes?category=HYPOTHETICAL_BACKTEST&account_context=DEMO')[1]['outcomes']), 2)
            self.assertEqual(self.call('GET', '/api/outcomes?category=VERIFIED_BROKER_OUTCOME')[1]['outcomes'], [])
            self.assertEqual(self.call('GET', '/api/outcomes?category=BAD')[0], 400)
            self.assertEqual(self.call('GET', '/api/outcomes?category=UNKNOWN_OUTCOME&category=UNKNOWN_OUTCOME')[0], 400)
            self.assertEqual(self.raw_call('GET', '/api/dashboard/outcomes', headers={'Cookie':cookie, 'Origin':'https://evil.example'})[0], 403)
            self.assertEqual(self.raw_call('GET', '/api/dashboard/outcomes', headers={'Cookie':cookie})[0], 200)
            self.assertEqual(self.raw_call('POST', '/api/dashboard/market-research', json.dumps(payload)[:-1] + ',"asset":"EUR/USD"}', auth)[0], 400)
            after = self.server.state.status()
            self.assertEqual(after['signal'], 'WAIT')
            self.assertEqual(after['observation_revision'], before['observation_revision'])

    def test_ambiguous_request_headers_and_framing_rejected(self):
        body = json.dumps(event()).encode()
        host = f'127.0.0.1:{self.server.server_port}'
        def raw(headers):
            conn = http.client.HTTPSConnection('127.0.0.1', self.server.server_port, context=self.client_context, timeout=3)
            conn.putrequest('POST', '/api/detection/event', skip_host=True, skip_accept_encoding=True)
            for name, value in headers: conn.putheader(name, value)
            conn.endheaders(body)
            response = conn.getresponse(); code = response.status; response.read(); conn.close(); return code
        base = [('Host',host), ('X-Local-Token',self.token), ('Content-Length',str(len(body)))]
        self.assertEqual(raw(base + [('Host',host)]), 403)
        self.assertEqual(raw(base + [('X-Local-Token',self.token)]), 401)
        self.assertEqual(raw(base + [('Content-Length',str(len(body)))]), 400)
        self.assertEqual(raw(base + [('Transfer-Encoding','identity')]), 400)
        self.assertEqual(raw([('Host',host), ('X-Local-Token',self.token), ('Content-Length','+' + str(len(body)))]), 400)
        self.assertEqual(raw(base + [('Origin',f'https://{host}')]), 403)

    def test_idle_tls_handshake_does_not_block_other_clients(self):
        # A TCP peer that never starts TLS used to block the accept loop before
        # the handler timeout and worker limit could take effect.
        with socket.create_connection(('127.0.0.1', self.server.server_port), timeout=2):
            code, result = self.call('GET', '/api/status')
            self.assertEqual(code, 200)
            self.assertEqual(result['status']['signal'], 'WAIT')

    def test_screen_rescan_https_rechecks_latest_frame_and_remains_wait(self):
        status, response = self.call('POST', '/api/detection/event', event())
        self.assertEqual(status, 200)
        current = response['status']
        _, lease_response = self.call('POST', '/api/screen/start', {'instance':current['observation_instance'],
                                                                     'revision':current['observation_revision']})
        lease = lease_response['lease']; now_ms = int(time.time() * 1000)
        first = {'lease':lease, 'frame_id':1, 'observed_at_ms':now_ms,
                 'geometry_status':'PARTIAL', 'candidates':1, 'ocr_status':'OCR_ESTIMATE'}
        self.assertEqual(self.call('POST', '/api/screen/frame', first)[0], 200)
        baseline = {'lease':lease, 'frame_id':1}
        self.assertEqual(self.call('POST', '/api/screen/rescan/start', baseline, token='bad')[0], 401)
        self.assertEqual(self.call('POST', '/api/screen/rescan/start', baseline, origin='https://evil.example')[0], 403)
        code, ticket = self.call('POST', '/api/screen/rescan/start', baseline)
        self.assertEqual(code, 200)
        # Acquire the synthetic next frame after the ticket response, rather
        # than backdating it to the first request's time.
        time.sleep(0.01)  # Capture timestamps have millisecond resolution.
        second = {**first, 'frame_id':2, 'observed_at_ms':int(time.time() * 1000)}
        self.assertEqual(self.call('POST', '/api/screen/frame', second)[0], 200)
        request = {'lease':lease, 'rescan':ticket['rescan'], 'frame_id':2}
        code, result = self.call('POST', '/api/screen/rescan/finish', request)
        self.assertEqual(code, 200); self.assertEqual(result['state'], 'WAIT')
        self.assertEqual(result['status']['signal'], 'WAIT')
        self.assertEqual(len(result['status']['gate_evaluation']['gates']), 28)
        self.assertTrue(all(g['status'] == 'UNKNOWN' for g in result['status']['gate_evaluation']['gates']))
        rescan_gate = next(g for g in result['status']['gate_evaluation']['gates'] if g['id'] == 'FINAL_RESCAN')
        self.assertEqual((rescan_gate['evidence_source'], rescan_gate['source_frame_id']), ('SCREEN', 2))
        self.assertEqual(rescan_gate['provenance']['status'], 'CLIENT_CLAIM')
        self.assertEqual(self.call('POST', '/api/screen/rescan/finish', request)[0], 400)

    def test_https_unknown_ocr_invalidates_diagnostic_ticket(self):
        code, response = self.call('POST', '/api/detection/event', event())
        self.assertEqual(code, 200)
        status = response['status']
        code, lease_result = self.call('POST', '/api/screen/start',
            {'instance':status['observation_instance'], 'revision':status['observation_revision']})
        self.assertEqual(code, 200); lease = lease_result['lease']
        first = {'lease':lease, 'frame_id':1, 'observed_at_ms':int(time.time() * 1000),
                 'geometry_status':'PARTIAL', 'candidates':1, 'ocr_status':'OCR_ESTIMATE'}
        self.assertEqual(self.call('POST', '/api/screen/frame', first)[0], 200)
        code, ticket = self.call('POST', '/api/screen/rescan/start', {'lease':lease, 'frame_id':1})
        self.assertEqual(code, 200); time.sleep(0.01)
        unknown = {**first, 'frame_id':2, 'observed_at_ms':int(time.time() * 1000), 'ocr_status':'OCR_UNKNOWN'}
        self.assertEqual(self.call('POST', '/api/screen/frame', unknown)[0], 200)
        self.assertEqual(self.call('POST', '/api/screen/rescan/start', {'lease':lease, 'frame_id':2})[0], 400)
        time.sleep(0.01)
        current = {**first, 'frame_id':3, 'observed_at_ms':int(time.time() * 1000)}
        self.assertEqual(self.call('POST', '/api/screen/frame', current)[0], 200)
        self.assertEqual(self.call('POST', '/api/screen/rescan/finish',
            {'lease':lease, 'rescan':ticket['rescan'], 'frame_id':3})[0], 400)
        self.assertEqual(self.call('GET', '/api/status')[1]['status']['signal'], 'WAIT')

    def test_https_rescan_rejects_delayed_pre_ticket_frame(self):
        code, response = self.call('POST', '/api/detection/event', event())
        self.assertEqual(code, 200)
        status = response['status']
        code, lease_response = self.call('POST', '/api/screen/start',
                                         {'instance':status['observation_instance'], 'revision':status['observation_revision']})
        self.assertEqual(code, 200)
        lease = lease_response['lease']
        first = {'lease':lease, 'frame_id':1, 'observed_at_ms':int(time.time() * 1000),
                 'geometry_status':'PARTIAL', 'candidates':1, 'ocr_status':'OCR_ESTIMATE'}
        self.assertEqual(self.call('POST', '/api/screen/frame', first)[0], 200)
        time.sleep(0.01)
        delayed = {**first, 'frame_id':2, 'observed_at_ms':int(time.time() * 1000)}
        time.sleep(0.01)
        code, ticket = self.call('POST', '/api/screen/rescan/start', {'lease':lease, 'frame_id':1})
        self.assertEqual(code, 200)
        self.assertEqual(self.call('POST', '/api/screen/frame', delayed)[0], 200)
        request = {'lease':lease, 'rescan':ticket['rescan'], 'frame_id':2}
        self.assertEqual(self.call('POST', '/api/screen/rescan/finish', request)[0], 400)
        self.assertEqual(self.call('POST', '/api/screen/rescan/finish', request)[0], 400)
        code, current = self.call('GET', '/api/status')
        self.assertEqual(code, 200)
        self.assertEqual(current['status']['signal'], 'WAIT')
        gate = next(g for g in current['status']['gate_evaluation']['gates'] if g['id'] == 'FINAL_RESCAN')
        self.assertIsNone(gate['provenance'])

    def test_geometry_association_https_to_tracker_and_eligibility(self):
        histories = []
        for field in ('outcome_history', 'early_history', 'mtf_history', 'pattern_history', 'zone_history'):
            history = Mock(); histories.append(history)
            self.addCleanup(setattr, self.server, field, getattr(self.server, field))
            setattr(self.server, field, history)
        code, response = self.call('POST', '/api/detection/event', event())
        self.assertEqual(code, 200)
        status = response['status']
        code, start = self.call('POST', '/api/screen/start', {'instance':status['observation_instance'],
                                                                'revision':status['observation_revision']})
        self.assertEqual(code, 200)
        segment = '12345678-1234-4abc-8def-123456789abc'
        def submit(i, **extra):
            time.sleep(0.01)
            body = {'lease':start['lease'], 'frame_id':i, 'observed_at_ms':int(time.time()*1000),
                    'geometry_status':'PARTIAL', 'candidates':2, 'ocr_status':'NOT_SAMPLED',
                    'geometry_association':{'frame_id':i, 'segment_id':segment, 'capture_generation':2,
                                            'elapsed_ms':i*1000, 'samples':i}, **extra}
            return self.call('POST', '/api/screen/frame', body)
        code, one = submit(2); self.assertEqual(code, 200)
        self.assertEqual(one['status']['screen_diagnostic']['geometry_tracking']['reason'], 'FIRST_DELIVERED_FRAME')
        code, two = submit(3); self.assertEqual(code, 200)
        diagnostic = two['status']['screen_diagnostic']
        self.assertEqual((diagnostic['geometry_tracking']['reason'], diagnostic['geometry_tracking']['delivered_samples']),
                         ('CONSECUTIVE_CLIENT_CLAIMS', 2))
        self.assertEqual(diagnostic['research_eligibility']['indicators']['status'], 'BLOCK')
        self.assertEqual(diagnostic['research_eligibility']['history']['status'], 'BLOCK')
        self.assertEqual(two['status']['signal'], 'WAIT')
        estimate = {'open':'1.20','high':'1.30','low':'1.10','close':'1.25'}
        code, axis = submit(4, estimate=estimate, estimate_source='OCR_AXIS_UNVERIFIED'); self.assertEqual(code, 200)
        result = axis['status']; diagnostic = result['screen_diagnostic']
        self.assertEqual(result['signal'], 'WAIT')
        self.assertEqual((result['k3']['status'], result['k3']['performed']), ('BLOCKED', False))
        self.assertEqual(diagnostic['single_frame_research']['input_context']['scale_source_claim'], 'OCR_AXIS_UNVERIFIED')
        self.assertEqual(diagnostic['research_eligibility']['candidate_validation']['scale'], 'OCR_AXIS_CLIENT_CLAIM_UNVERIFIED')
        self.assertTrue(all(diagnostic['research_eligibility'][key]['status'] == 'BLOCK' for key in
                            ('indicators', 'pattern_lifecycle', 'zones', 'multi_timeframe', 'history')))
        self.assertNotIn('1.25', json.dumps(self.server.state.screen_lease, default=str))
        code, gap = submit(6); self.assertEqual(code, 200)
        self.assertEqual(gap['status']['screen_diagnostic']['geometry_tracking']['reason'], 'DELIVERY_GAP')
        code, later = self.call('GET', '/api/status'); self.assertEqual(code, 200)
        self.assertEqual(later['status']['screen_diagnostic']['geometry_tracking']['frame_id'], 6)
        self.assertEqual(later['status']['screen_diagnostic']['single_frame_research']['status'], 'UNKNOWN')
        for history in histories:
            history.record_research.assert_not_called()

    def test_screen_metadata_https_contract_is_wait_only_and_not_browser_writable(self):
        status, result = self.call('POST', '/api/detection/event', event())
        self.assertEqual(status, 200)
        current = result['status']
        start = {'instance':current['observation_instance'], 'revision':current['observation_revision']}
        self.assertEqual(self.call('POST', '/api/screen/start', start, token='bad')[0], 401)
        self.assertEqual(self.call('POST', '/api/screen/start', start, origin='https://evil.example')[0], 403)
        status, lease = self.call('POST', '/api/screen/start', start)
        self.assertEqual(status, 200)
        frame = {'lease':lease['lease'], 'frame_id':1, 'observed_at_ms':int(time.time() * 1000),
                 'geometry_status':'PARTIAL', 'candidates':1, 'ocr_status':'OCR_ESTIMATE',
                 'estimate':{'open':'1.125', 'high':'1.200', 'low':'1.000', 'close':'1.175'}, 'timeframe_seconds':300}
        status, response = self.call('POST', '/api/screen/frame', frame)
        self.assertEqual(status, 200)
        self.assertEqual(response['status']['signal'], 'WAIT')
        self.assertEqual(response['status']['screen_diagnostic']['classification'], 'CLIENT_CLAIM')
        self.assertEqual(next(g for g in response['status']['gate_evaluation']['gates'] if g['id'] == 'SCREEN_CURRENT')['status'], 'UNKNOWN')
        research = response['status']['screen_diagnostic']['single_frame_research']
        self.assertEqual((research['status'], research['frame_id'], research['confirmation'], research['decision']),
                         ('SINGLE_FRAME_UNVERIFIED', 1, 'UNCONFIRMED', 'BLOCK'))
        self.assertEqual(research['closure'], 'UNKNOWN')
        code, later = self.call('GET', '/api/status')
        self.assertEqual(code, 200)
        self.assertEqual(later['status']['screen_diagnostic']['single_frame_research'], {'status':'UNKNOWN', 'decision':'BLOCK'})
        candle_gate = next(g for g in response['status']['gate_evaluation']['gates'] if g['id'] == 'CANDLE_INTEGRITY')
        self.assertEqual(candle_gate['status'], 'UNKNOWN'); self.assertEqual(candle_gate['evidence_source'], 'SCREEN_ESTIMATED')
        tf_gate = next(g for g in response['status']['gate_evaluation']['gates'] if g['id'] == 'TIMEFRAME_VERIFIED')
        self.assertEqual((tf_gate['status'], tf_gate['evidence_source']), ('UNKNOWN', 'OCR_ESTIMATE'))
        self.assertEqual(tf_gate['provenance']['status'], 'CLIENT_CLAIM')
        self.assertNotIn('1.125', json.dumps(response))
        self.assertEqual(self.call('POST', '/api/screen/frame', frame)[0], 400)
        self.assertEqual(self.call('POST', '/api/screen/stop', {'lease':lease['lease']})[0], 200)

    def test_dashboard_login_session_and_logout(self):
        status, headers, body = self.raw_call('GET', '/')
        self.assertEqual(status, 200)
        self.assertIn(b'Local bridge token', body)
        self.assertIn("default-src 'none'", headers['Content-Security-Policy'])
        self.assertEqual(self.raw_call('GET', '/api/dashboard/status')[0], 401)
        status, headers, body = self.login()
        self.assertEqual(status, 303)
        cookie = headers['Set-Cookie']
        self.assertIn('HttpOnly', cookie)
        self.assertIn('Secure', cookie)
        self.assertIn('SameSite=Strict', cookie)
        self.assertNotIn(self.token, cookie)
        self.assertNotIn(self.token.encode(), body)
        cookie_header = {'Cookie': cookie.split(';', 1)[0]}
        self.assertIn(b'Market overview', self.raw_call('GET', '/', headers=cookie_header)[2])
        status, _, body = self.raw_call('GET', '/api/dashboard/status', headers=cookie_header)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)['status']['signal'], 'WAIT')
        self.assertNotIn(self.token.encode(), body)
        headers = {**cookie_header, 'Origin': f'https://127.0.0.1:{self.server.server_port}'}
        self.assertEqual(self.raw_call('POST', '/dashboard/logout', headers=headers)[0], 303)
        self.assertEqual(self.raw_call('GET', '/api/dashboard/status', headers=cookie_header)[0], 401)

    def test_dashboard_reflects_local_observation_and_staleness(self):
        _, headers, _ = self.login()
        cookie = headers['Set-Cookie'].split(';', 1)[0]
        self.assertEqual(self.call('POST', '/api/detection/event', event('GBP/USD'))[0], 200)
        status, _, body = self.raw_call('GET', '/api/dashboard/status', headers={'Cookie': cookie})
        self.assertEqual(status, 200)
        result = json.loads(body)['status']
        self.assertEqual(result['detection']['asset'], 'GBP/USD')
        self.assertEqual(result['detection']['status'], 'UNVERIFIED')
        self.assertEqual(result['signal'], 'WAIT')
        self.assertEqual(result['price']['status'], 'UNAVAILABLE')
        gates = result['gate_evaluation']
        self.assertEqual(gates['decision'], 'WAIT')
        self.assertEqual(len(gates['gates']), 28)
        self.assertEqual(len(gates['blocking_gates']), 28)
        self.assertTrue(all(g['status'] == 'UNKNOWN' for g in gates['gates']))
        self.assertEqual(next(g for g in gates['gates'] if g['id'] == 'PAIR_VERIFIED')['evidence_source'], 'ACCESSIBILITY')
        with self.server.state.lock:
            self.server.state.event['timestamp'] = time.time() - TTL - 1
        _, _, stale = self.raw_call('GET', '/api/dashboard/status', headers={'Cookie': cookie})
        self.assertEqual(json.loads(stale)['status']['detection']['status'], 'STALE')
        self.assertEqual(json.loads(stale)['status']['detection']['asset'], '')

    def test_client_cannot_supply_verified_gate_evidence(self):
        data = event()
        data.update(quality='VERIFIED', gate_evaluation={'decision':'CALL'}, source_quality='VERIFIED',
                    final_rescan='PASS', engine='REAL')
        code, _ = self.call('POST', '/api/detection/event', data)
        self.assertEqual(code, 400)  # Forged evidence fields are rejected, not interpreted.
        code, body = self.call('POST', '/api/detection/event', event())
        self.assertEqual(code, 200)
        status = body['status']
        self.assertEqual(status['signal'], 'WAIT')
        self.assertEqual(status['gate_evaluation']['decision'], 'WAIT')
        self.assertTrue(all(g['status'] == 'UNKNOWN' for g in status['gate_evaluation']['gates']))
        self.assertEqual(len(status['gate_evaluation']['blocking_gates']), 28)
        for gate in status['gate_evaluation']['gates']:
            provenance = gate['provenance']
            if provenance is not None:
                self.assertEqual(provenance['status'], 'CLIENT_CLAIM')
                self.assertEqual(provenance['integrity'], 'NOT_AUTHENTICATED')
                self.assertEqual(provenance['revision'], status['observation_revision'])
                self.assertIsNone(provenance['frame_id'])
                self.assertIsNone(provenance['timeframe_seconds'])

    def test_duplicate_json_keys_rejected_at_event_boundary(self):
        before = self.server.state.status()['observation_revision']
        payload = json.dumps(event())[:-1] + ',"source":"ACCESSIBILITY"}'
        code, _, _ = self.raw_call('POST', '/api/detection/event', payload, {'X-Local-Token': self.token})
        self.assertEqual(code, 400)
        self.assertEqual(self.server.state.status()['observation_revision'], before)
        self.assertEqual(self.server.state.status()['signal'], 'WAIT')

    def test_manual_risk_preview_https_is_scoped_ephemeral_and_wait_only(self):
        from backend.tests.test_risk_controls import args
        path = '/api/dashboard/risk-preview'
        payload = args(); del payload['now']  # Server owns the evaluation time.
        headers = {'Origin':f'https://127.0.0.1:{self.server.server_port}', 'Content-Type':'application/json'}
        self.assertEqual(self.raw_call('POST', path, json.dumps(payload), headers)[0], 403)
        _, login_headers, _ = self.login(); headers['Cookie'] = login_headers['Set-Cookie'].split(';', 1)[0]
        self.assertEqual(self.raw_call('POST', path, json.dumps(payload), {**headers, 'Origin':'https://evil.example'})[0], 403)
        before = self.server.state.status()
        code, _, raw = self.raw_call('POST', path, json.dumps(payload), headers)
        self.assertEqual(code, 200)
        result = json.loads(raw)['risk_preview']
        self.assertEqual((result['decision'], result['news_status']), ('WAIT', 'NEWS_DATA_UNAVAILABLE'))
        self.assertEqual(result['account_context'], 'DEMO')
        self.assertEqual(result['position_calculator']['max_units_floor'], '40')
        payload['market_type'] = 'OTC'
        self.assertEqual(self.raw_call('POST', path, json.dumps(payload), headers)[0], 400)
        payload['market_type'] = 'NORMAL'; payload['account_context'] = 'UNKNOWN'
        self.assertEqual(self.raw_call('POST', path, json.dumps(payload), headers)[0], 400)
        payload['account_context'] = 'REAL'; payload['risk_percent'] = '99'
        code, _, raw = self.raw_call('POST', path, json.dumps(payload), headers)
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(raw)['risk_preview']['decision'], 'BLOCK')
        after = self.server.state.status()
        self.assertEqual(after['observation_revision'], before['observation_revision'])
        self.assertEqual(after['signal'], 'WAIT')

    def test_historical_replay_is_authenticated_and_cannot_activate_signal(self):
        path = '/api/dashboard/candle-replay'
        origin = f'https://127.0.0.1:{self.server.server_port}'
        data = {'csv': 'datetime,open,high,low,close\n2026-01-01T00:00:00Z,1,2,0.5,1.1\n',
                'asset': 'EUR/USD', 'market_type': 'NORMAL', 'period_seconds': 60, 'account_context':'DEMO'}
        body = json.dumps(data)
        headers = {'Origin': origin, 'Content-Type': 'application/json'}
        self.assertEqual(self.raw_call('POST', path, body, headers)[0], 403)
        _, result, _ = self.login()
        headers['Cookie'] = result['Set-Cookie'].split(';', 1)[0]
        self.assertEqual(self.raw_call('POST', path, body, {**headers, 'Origin': 'https://evil.example'})[0], 403)
        code, _, raw = self.raw_call('POST', path, body, headers)
        self.assertEqual(code, 200)
        replay = json.loads(raw)['research']
        self.assertEqual(replay['signal'], 'BLOCK')
        self.assertEqual(replay['source_status'], 'UNVERIFIED_IMPORT')
        self.assertEqual(self.server.state.status()['signal'], 'WAIT')
        data['market_type'] = 'OTC'
        self.assertEqual(self.raw_call('POST', path, json.dumps(data), headers)[0], 400)
        self.assertEqual(self.raw_call('POST', path, 'a' * 128001, headers)[0], 400)

    def test_dual_market_research_endpoint_is_isolated_and_authenticated(self):
        path = '/api/dashboard/market-research'
        origin = f'https://127.0.0.1:{self.server.server_port}'
        data = {'csv': 'datetime,open,high,low,close\n2026-01-01T00:00:00Z,1,2,0.5,1.1\n',
                'asset': 'EUR/USD', 'market_type': 'NORMAL', 'period_seconds': 60, 'account_context':'DEMO'}
        headers = {'Origin': origin, 'Content-Type': 'application/json'}
        self.assertEqual(self.raw_call('POST', path, json.dumps(data), headers)[0], 403)
        _, result, _ = self.login(); headers['Cookie'] = result['Set-Cookie'].split(';', 1)[0]
        self.assertEqual(self.raw_call('POST', path, json.dumps(data), {**headers, 'Origin':'https://evil.example'})[0], 403)
        code, _, raw = self.raw_call('POST', path, json.dumps(data), headers)
        self.assertEqual(code, 200)
        result = json.loads(raw)['research']
        self.assertEqual(result['engine_id'], 'REAL_RESEARCH')
        self.assertEqual(result['classification_status'], 'REAL_MARKET_UNVERIFIED')
        self.assertEqual(result['account_context'], 'DEMO')
        self.assertEqual(result['candle_walk_forward']['status'], 'INSUFFICIENT_SAMPLE')
        self.assertEqual(len(result['input_utf8_sha256']), 64)
        self.assertEqual(result['signal'], 'BLOCK')
        self.assertEqual(self.server.state.status()['signal'], 'WAIT')
        data['market_type'] = 'OTC'
        self.assertEqual(self.raw_call('POST', path, json.dumps(data), headers)[0], 400)
        data['market_type'] = 'UNKNOWN'
        self.assertEqual(self.raw_call('POST', path, json.dumps(data), headers)[0], 400)
        data['market_type'] = 'NORMAL'; data['account_context'] = 'UNKNOWN'
        self.assertEqual(self.raw_call('POST', path, json.dumps(data), headers)[0], 400)
        del data['account_context']
        self.assertEqual(self.raw_call('POST', path, json.dumps(data), headers)[0], 400)

    def test_strict_import_preview_and_replay_are_isolated(self):
        import base64, hashlib
        with self.server.session_lock: self.server.login_attempts.clear()
        origin = f'https://127.0.0.1:{self.server.server_port}'
        raw = b'\xef\xbb\xbfdatetime,open,high,low,close\n2026-01-01T00:00:00Z,1,2,0.5,1\n'
        preview = {'csv_base64':base64.b64encode(raw).decode(), 'asset':'EUR/USD', 'market_type':'NORMAL', 'period_seconds':60, 'account_context':'DEMO'}
        auth = {'Origin':origin, 'Content-Type':'application/json'}
        self.assertEqual(self.raw_call('POST','/api/dashboard/import-preview',json.dumps(preview),auth)[0],403)
        _, headers, _ = self.login(); auth['Cookie'] = headers['Set-Cookie'].split(';',1)[0]
        self.assertEqual(self.raw_call('POST','/api/dashboard/import-preview',json.dumps(preview),{**auth,'Origin':'https://evil.example'})[0],403)
        status, _, body = self.raw_call('POST','/api/dashboard/import-preview',json.dumps(preview),auth)
        self.assertEqual(status,200)
        result = json.loads(body)['preview']
        self.assertEqual(result['source_reference'], 'sha256:' + hashlib.sha256(raw).hexdigest())
        self.assertEqual((result['state'],result['eligibility'],result['decision']),('VALIDATED','BLOCKED','BLOCK'))
        research = {k:v for k,v in preview.items() if k != 'csv_base64'}; research['csv'] = raw.decode('utf-8')
        status, _, body = self.raw_call('POST','/api/dashboard/strict-market-research',json.dumps(research),auth)
        self.assertEqual(status,200)
        output = json.loads(body)['research']
        self.assertEqual(output['strict_import_previews'][0]['source_reference'],result['source_reference'])
        self.assertEqual(output['signal'],'BLOCK')
        self.assertEqual(self.server.state.status()['signal'],'WAIT')
        research['csv'] += '2026-01-01T00:02:00Z,1,2,.5,1\n'
        status, _, body = self.raw_call('POST','/api/dashboard/strict-market-research',json.dumps(research),auth)
        self.assertEqual(status,422)
        self.assertEqual(json.loads(body)['previews'][0]['issues'][0]['code'],'MISSING_INTERVAL')
        self.assertEqual(self.server.state.status()['signal'],'WAIT')
        research['csv'] = raw.decode('utf-8')
        research['context_period_seconds'] = 300
        research['context_csv'] = 'datetime,open,high,low,close,account_context\n2026-01-01T00:00:00Z,1,2,.5,1,REAL\n'
        status, _, body = self.raw_call('POST','/api/dashboard/strict-market-research',json.dumps(research),auth)
        self.assertEqual(status,422)
        self.assertEqual(json.loads(body)['previews'][1]['issues'][0]['code'],'SCOPE_MISMATCH')
        del research['context_csv']; del research['context_period_seconds']
        status, _, body = self.raw_call('POST','/api/dashboard/strict-market-research',json.dumps(research),auth)
        self.assertEqual(status,200)  # no stale rejected batch reused on recovery
        self.assertEqual(json.loads(body)['research']['signal'],'BLOCK')
        research['csv'] = 42
        self.assertEqual(self.raw_call('POST','/api/dashboard/strict-market-research',json.dumps(research),auth)[0],400)
        preview['csv_base64'] = 'invalid!'
        self.assertEqual(self.raw_call('POST','/api/dashboard/import-preview',json.dumps(preview),auth)[0],400)

    def test_research_datasets_and_external_https_are_scoped_and_wait_only(self):
        from backend.research_datasets import ResearchDatasetHistory
        with self.server.session_lock: self.server.login_attempts.clear()
        with tempfile.TemporaryDirectory() as directory:
            self.server.dataset_history = ResearchDatasetHistory(Path(directory)/'datasets.sqlite')
            self.addCleanup(setattr, self.server, 'dataset_history', None)
            origin = f'https://127.0.0.1:{self.server.server_port}'
            auth = {'Origin':origin,'Content-Type':'application/json'}
            self.assertEqual(self.raw_call('GET','/api/dashboard/candle-datasets?account_context=DEMO')[0],401)
            self.assertEqual(self.raw_call('POST','/api/dashboard/external-research','{}',auth)[0],403)
            _, headers, _ = self.login(); auth['Cookie'] = headers['Set-Cookie'].split(';',1)[0]
            session = auth['Cookie'].split('=',1)[1]
            def remove_test_session():
                with self.server.session_lock: self.server.sessions.pop(session, None)
            self.addCleanup(remove_test_session)
            data={'csv':'datetime,open,high,low,close\n2026-01-01T00:00:00Z,1,2,.5,1\n',
                  'asset':'EUR/USD','market_type':'NORMAL','period_seconds':60,'account_context':'DEMO'}
            status, _, body = self.raw_call('POST','/api/dashboard/strict-market-research',json.dumps(data),auth)
            self.assertEqual(status,200)
            research=json.loads(body)['research']; ident=research['dataset_ids'][0]
            self.assertEqual(research['dataset_history_status'],'RECORDED_OR_EXISTING')
            code, _, body=self.raw_call('GET','/api/dashboard/candle-datasets?account_context=DEMO',headers={'Cookie':auth['Cookie']})
            self.assertEqual(code,200); self.assertEqual(json.loads(body)['datasets'][0]['id'],ident)
            code, _, body=self.raw_call('GET','/api/dashboard/candle-datasets?account_context=REAL',headers={'Cookie':auth['Cookie']})
            self.assertEqual(json.loads(body)['datasets'],[])
            replay={'id':ident,'account_context':'REAL'}
            self.assertEqual(self.raw_call('POST','/api/dashboard/candle-dataset-replay',json.dumps(replay),auth)[0],400)
            replay['account_context']='DEMO'
            code, _, body=self.raw_call('POST','/api/dashboard/candle-dataset-replay',json.dumps(replay),auth)
            self.assertEqual(code,200); self.assertEqual(json.loads(body)['research']['signal'],'BLOCK')
            compare={'left':ident,'right':ident,'account_context':'DEMO'}
            code, _, body=self.raw_call('POST','/api/dashboard/candle-dataset-compare',json.dumps(compare),auth)
            self.assertEqual((code,json.loads(body)['comparison']['overlap']),(200,1))
            def external(pair,market,interval,now):
                return {'source':'Twelve Data','pair':pair,'market_type':'NORMAL','broker_compatible':False,
                        'candles':[{'timestamp':int(now//60)*60-60,'open':1,'high':2,'low':.5,'close':1}]}
            with patch('backend.market_data.fetch_twelve_data',side_effect=external):
                code, _, body=self.raw_call('POST','/api/dashboard/external-research',json.dumps({'asset':'EUR/USD','period_seconds':60}),auth)
            result=json.loads(body); self.assertEqual(code,200)
            self.assertEqual((result['research']['source_status'],result['research']['account_context'],result['research']['signal']),('EXTERNAL_PROVIDER_UNVERIFIED','UNKNOWN','BLOCK'))
            self.assertEqual(result['research']['dataset_history_status'],'RECORDED_OR_EXISTING')
            self.assertEqual(self.server.state.status()['signal'],'WAIT')
            self.assertEqual(self.raw_call('POST','/api/dashboard/external-research',json.dumps({'asset':'EUR/USD','period_seconds':60,'key':'secret'}),auth)[0],400)
            self.assertEqual(self.raw_call('POST','/api/dashboard/candle-dataset-replay',json.dumps(replay),{**auth,'Origin':'https://evil.example'})[0],403)

    def test_live_admission_bridge_rejects_client_promotion_and_corrupt_storage(self):
        from backend.live_evidence_store import VerifiedLiveStore
        with self.server.session_lock: self.server.login_attempts.clear()
        with tempfile.TemporaryDirectory() as directory:
            db=Path(directory)/'live.sqlite'
            self.server.live_store=VerifiedLiveStore(db)
            self.addCleanup(setattr,self.server,'live_store',None)
            forged=event(verified=True, source_identity='APPROVED', closure='CLOSED')
            self.assertEqual(self.call('POST','/api/detection/event',forged)[0],400)
            self.assertEqual(self.call('POST','/api/live/acquire',{'verified':True})[0],404)
            self.assertEqual(self.call('POST','/api/live/acquire',{},token='bad')[0],401)
            status, data=self.call('GET','/api/status')
            self.assertEqual(status,200)
            self.assertEqual(data['status']['live_source']['configured_sources'],0)
            self.assertEqual((data['status']['signal'],data['status']['k3']['status'],data['status']['k3']['performed']),('WAIT','BLOCKED',False))
            self.assertEqual(data['status']['live_admission']['confirmed_signal'],'BLOCK')
            _, headers, _=self.login(); cookie=headers['Set-Cookie'].split(';',1)[0]
            session=cookie.split('=',1)[1]
            def cleanup_session():
                with self.server.session_lock: self.server.sessions.pop(session,None)
            self.addCleanup(cleanup_session)
            status, _, raw=self.raw_call('GET','/api/dashboard/status',headers={'Cookie':cookie})
            self.assertEqual(status,200)
            self.assertEqual(json.loads(raw)['status']['live_evidence_storage']['candles'],0)
            with sqlite3.connect(db) as connection: connection.execute('DROP TRIGGER verified_candles_no_delete')
            status, _, raw=self.raw_call('GET','/api/dashboard/status',headers={'Cookie':cookie})
            storage=json.loads(raw)['status']['live_evidence_storage']
            self.assertEqual((status,storage['state'],storage['decision']),(200,'BLOCKED','WAIT'))
            self.assertEqual(storage['reason'],'LIVE_STORE_UNAVAILABLE_OR_CORRUPT')

    def test_chart_shapes_via_authenticated_replay_do_not_authorize_live_signal(self):
        from backend.tests.test_candle_intelligence import row, csv_rows
        _, headers, _ = self.login()
        auth = {'Origin':f'https://127.0.0.1:{self.server.server_port}', 'Content-Type':'application/json',
                'Cookie':headers['Set-Cookie'].split(';', 1)[0]}
        highs = [2,3,5,3,2,2,2,3,5,3,2,2]
        rows = [row(i, str(v-.5), str(v), str(.5 if i == 5 else v-1), str(v-.5)) for i,v in enumerate(highs)]
        payload = {'csv':csv_rows(rows), 'asset':'EUR/USD', 'market_type':'NORMAL', 'period_seconds':60, 'account_context':'DEMO'}
        status, _, raw = self.raw_call('POST', '/api/dashboard/market-research', json.dumps(payload), auth)
        self.assertEqual(status, 200)
        report = json.loads(raw)['research']
        shape = report['cycles'][-1]['chart_pattern_shapes'][0]
        self.assertEqual((shape['name'], shape['confirmation'], shape['directional_signal']), ('DOUBLE_TOP_SHAPE', 'UNCONFIRMED', False))
        self.assertEqual((report['signal'], self.server.state.status()['signal']), ('BLOCK', 'WAIT'))
        payload['market_type'] = 'OTC'
        self.assertEqual(self.raw_call('POST', '/api/dashboard/market-research', json.dumps(payload), auth)[0], 400)

    def test_opt_in_early_history_https_persistence_and_account_filters(self):
        from backend.detection_history import EarlyResearchHistory
        from backend.tests.test_early_research import dataset
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'early.sqlite'
            self.server.early_history = EarlyResearchHistory(path)
            self.addCleanup(setattr, self.server, 'early_history', None)
            _, headers, _ = self.login()
            cookie = headers['Set-Cookie'].split(';', 1)[0]
            auth = {'Origin':f'https://127.0.0.1:{self.server.server_port}', 'Content-Type':'application/json', 'Cookie':cookie}
            payload = {'csv':dataset(60), 'asset':'EUR/USD', 'market_type':'NORMAL', 'period_seconds':60, 'account_context':'DEMO'}
            self.assertEqual(self.raw_call('GET', '/api/dashboard/early-history?account_context=DEMO')[0], 401)
            status, _, raw = self.raw_call('POST', '/api/dashboard/market-research', json.dumps(payload), auth)
            self.assertEqual(status, 200); self.assertEqual(json.loads(raw)['research']['early_history_status'], 'RECORDED_HYPOTHESES')
            self.assertEqual(self.raw_call('GET', '/api/dashboard/early-history', headers={'Cookie':cookie})[0], 400)
            self.assertEqual(self.raw_call('GET', '/api/dashboard/early-history?account_context=DEMO&account_context=REAL', headers={'Cookie':cookie})[0], 400)
            self.server.early_history = EarlyResearchHistory(path)  # reopen after restart
            status, _, raw = self.raw_call('GET', '/api/dashboard/early-history?account_context=DEMO', headers={'Cookie':cookie})
            self.assertEqual(status, 200); self.assertEqual(len(json.loads(raw)['hypotheses']), 1)
            self.assertEqual(json.loads(raw)['hypotheses'][0]['lifecycle']['status'], 'EXPIRED')
            self.assertEqual(self.call('GET', '/api/early-history?account_context=REAL')[1]['hypotheses'], [])
            payload['account_context'] = 'REAL'
            self.assertEqual(self.raw_call('POST', '/api/dashboard/market-research', json.dumps(payload), auth)[0], 200)
            self.assertEqual(len(self.call('GET', '/api/early-history?account_context=REAL')[1]['hypotheses']), 1)
            self.assertEqual(len(self.call('GET', '/api/early-history?account_context=DEMO')[1]['hypotheses']), 1)
            payload['market_type'] = 'OTC'
            self.assertEqual(self.raw_call('POST', '/api/dashboard/market-research', json.dumps(payload), auth)[0], 400)
            self.assertEqual(self.server.state.status()['signal'], 'WAIT')

    def test_early_research_https_remains_experimental_and_account_scoped(self):
        from backend.tests.test_early_research import dataset
        _, headers, _ = self.login()
        auth = {'Origin':f'https://127.0.0.1:{self.server.server_port}', 'Content-Type':'application/json',
                'Cookie':headers['Set-Cookie'].split(';', 1)[0]}
        payload = {'csv':dataset(60), 'asset':'EUR/USD', 'market_type':'NORMAL', 'period_seconds':60,
                   'account_context':'DEMO', 'horizon_seconds':180}
        code, _, raw = self.raw_call('POST', '/api/dashboard/market-research', json.dumps(payload), auth)
        self.assertEqual(code, 200)
        result = json.loads(raw)['research']
        self.assertEqual(result['signal'], 'BLOCK')
        record = result['early_research']['records'][0]
        self.assertEqual((record['account_context_claim'], record['horizon_seconds'], record['decision']), ('DEMO', 180, 'BLOCK'))
        self.assertEqual((record['probability'], record['outcome']['classification']), (None, 'HYPOTHETICAL_ONLY'))
        self.assertEqual(self.server.state.status()['signal'], 'WAIT')
        payload['horizon_seconds'] = 42
        self.assertEqual(self.raw_call('POST', '/api/dashboard/market-research', json.dumps(payload), auth)[0], 400)
        payload['horizon_seconds'] = 60; payload['market_type'] = 'OTC'
        self.assertEqual(self.raw_call('POST', '/api/dashboard/market-research', json.dumps(payload), auth)[0], 400)

    def test_walk_forward_research_over_https_cannot_change_live_wait(self):
        from datetime import datetime, timedelta, timezone
        origin = f'https://127.0.0.1:{self.server.server_port}'
        _, result, _ = self.login()
        headers = {'Origin': origin, 'Content-Type': 'application/json', 'Cookie': result['Set-Cookie'].split(';', 1)[0]}
        start = datetime(2020, 1, 1, tzinfo=timezone.utc)
        rows = ['datetime,open,high,low,close']
        rows += [f'{(start + timedelta(minutes=i)).isoformat()},1,1.5,.5,{".8" if i % 2 else "1.2"}' for i in range(45)]
        data = {'csv': '\n'.join(rows), 'asset':'EUR/USD', 'market_type':'NORMAL', 'period_seconds':60, 'account_context':'DEMO'}
        code, _, raw = self.raw_call('POST', '/api/dashboard/market-research', json.dumps(data), headers)
        self.assertEqual(code, 200)
        research = json.loads(raw)['research']
        self.assertEqual(research['signal'], 'BLOCK')
        experiment = research['candle_walk_forward']
        self.assertEqual(experiment['status'], 'EXPERIMENTAL_UNVERIFIED')
        self.assertEqual(experiment['folds'][0]['test_hypothetical']['correct'], 10)
        self.assertEqual(self.server.state.status()['signal'], 'WAIT')
        self.assertEqual(research['source_status'], 'UNVERIFIED_IMPORT')
        self.assertEqual(research['calibration_status'], 'NOT_CALIBRATED')

    def test_opt_in_screen_diagnostics_https_account_boundary(self):
        from backend.detection_history import ScreenDiagnosticHistory
        with self.server.session_lock: self.server.login_attempts.clear()
        self.assertEqual(self.raw_call('GET', '/api/dashboard/screen-history')[0], 401)
        self.assertEqual(self.call('GET', '/api/screen-history', token='bad')[0], 401)
        history = ScreenDiagnosticHistory(self.config / 'screen-test.sqlite3')
        previous = self.server.state; self.server.state = State(screen_history=history)
        try:
            code, initial = self.call('POST', '/api/detection/event', event()); self.assertEqual(code, 200)
            s = initial['status']; code, started = self.call('POST', '/api/screen/start',
                {'instance':s['observation_instance'], 'revision':s['observation_revision']}); self.assertEqual(code, 200)
            time.sleep(0.01)
            body = {'lease':started['lease'], 'frame_id':2, 'observed_at_ms':int(time.time()*1000),
                    'geometry_status':'PARTIAL', 'candidates':2, 'ocr_status':'NOT_SAMPLED',
                    'geometry_association':{'frame_id':2, 'segment_id':'12345678-1234-4abc-8def-123456789abc',
                                            'capture_generation':1, 'elapsed_ms':2000, 'samples':2}}
            self.assertEqual(self.call('POST', '/api/screen/frame', body)[0], 200)
            _, headers, _ = self.login(); cookie = headers['Set-Cookie'].split(';',1)[0]
            self.assertEqual(self.raw_call('GET', '/api/dashboard/screen-history', headers={'Cookie':cookie, 'Origin':'https://evil.example'})[0], 403)
            code, _, raw = self.raw_call('GET', '/api/dashboard/screen-history', headers={'Cookie':cookie})
            data = json.loads(raw); self.assertEqual(code, 200)
            self.assertEqual(data['account_context'], 'UNKNOWN'); self.assertEqual(len(data['events']), 1)
            self.assertEqual(data['events'][0]['classification'], 'UNVERIFIED_DIAGNOSTIC')
            self.assertNotIn(b'12345678', raw); self.assertNotIn(b'CALL', raw)
            self.assertEqual(self.raw_call('GET', '/api/dashboard/screen-history?account_context=REAL', headers={'Cookie':cookie})[0], 400)
            self.assertEqual(self.call('GET', '/api/screen-history')[0], 200)
            time.sleep(0.01)
            body['frame_id'] = 3; body['observed_at_ms'] = int(time.time()*1000)
            body['geometry_association'].update(frame_id=3, samples=3, elapsed_ms=3000)
            with patch.object(history, 'record', side_effect=sqlite3.OperationalError('private')):
                code, result = self.call('POST', '/api/screen/frame', body)
            self.assertEqual(code, 200); self.assertEqual(result['status']['screen_history_status'], 'ERROR')
            code, _, raw = self.raw_call('GET', '/api/dashboard/screen-history', headers={'Cookie':cookie})
            self.assertEqual(json.loads(raw)['recording_status'], 'ERROR'); self.assertNotIn(b'private', raw)
        finally:
            self.server.state = previous

    def test_opt_in_wait_history_is_separate_private_and_authenticated(self):
        from backend.detection_history import WaitDecisionHistory
        self.assertEqual(self.raw_call('GET', '/api/dashboard/wait-history')[0], 401)
        self.assertEqual(self.call('GET', '/api/wait-history', token='bad')[0], 401)
        previous = self.server.state
        history = WaitDecisionHistory(self.config / 'wait-test.sqlite3')
        self.server.state = State(decision_history=history)
        try:
            self.assertEqual(self.call('POST', '/api/detection/event', event('EUR/USD'))[0], 200)
            self.assertEqual(self.call('POST', '/api/detection/event', event('GBP/USD'))[0], 200)
            _, headers, _ = self.login()
            cookie = headers['Set-Cookie'].split(';', 1)[0]
            self.assertEqual(self.raw_call('GET', '/api/dashboard/wait-history', headers={'Cookie':cookie, 'Origin':'https://evil.example'})[0], 403)
            code, _, body = self.raw_call('GET', '/api/dashboard/wait-history', headers={'Cookie':cookie})
            self.assertEqual(code, 200)
            result = json.loads(body)
            self.assertTrue(result['enabled'])
            self.assertTrue(result['decisions'])
            self.assertTrue(all(x['state'] in ('WAIT','EXPIRED','INVALIDATED') for x in result['decisions']))
            self.assertNotIn(self.token.encode(), body)
            self.assertNotIn(b'CALL', body); self.assertNotIn(b'outcome', body)
            self.assertEqual(self.server.state.status()['signal'], 'WAIT')
        finally:
            self.server.state = previous

    def test_optional_history_requires_auth_and_contains_only_unverified_observations(self):
        from backend.detection_history import DetectionHistory
        history = DetectionHistory(self.config / 'detection-history.sqlite3')
        previous = self.server.state
        self.server.state = State(history)
        try:
            self.assertEqual(self.raw_call('GET', '/api/dashboard/history')[0], 401)
            self.assertEqual(self.call('POST', '/api/detection/event', event('GBP/USD'))[0], 200)
            _, headers, _ = self.login()
            cookie = headers['Set-Cookie'].split(';', 1)[0]
            code, _, body = self.raw_call('GET', '/api/dashboard/history', headers={'Cookie': cookie})
            self.assertEqual(code, 200)
            result = json.loads(body)
            self.assertEqual(result['observations'][0]['asset'], 'GBP/USD')
            self.assertEqual(result['observations'][0]['status'], 'UNVERIFIED')
            self.assertNotIn(self.token.encode(), body)
            self.assertNotIn(b'CALL', body)
            self.assertEqual(self.call('GET', '/api/history', token='wrong')[0], 401)
        finally:
            self.server.state = previous

    def test_dashboard_rejects_cross_origin_and_host_rebinding(self):
        form = urlencode({'token': self.token})
        content = {'Content-Type': 'application/x-www-form-urlencoded'}
        self.assertEqual(self.raw_call('POST', '/dashboard/login', form, content)[0], 403)
        self.assertEqual(self.raw_call('POST', '/dashboard/login', form, {**content, 'Origin': 'https://evil.example'})[0], 403)
        self.assertEqual(self.raw_call('GET', '/', headers={'Host': 'evil.example'})[0], 403)
        self.assertEqual(self.call('POST', '/api/detection/event', event(), origin=f'https://127.0.0.1:{self.server.server_port}')[0], 403)

    def test_expired_dashboard_session_is_rejected(self):
        _, headers, _ = self.login()
        cookie = headers['Set-Cookie'].split(';', 1)[0]
        session = cookie.split('=', 1)[1]
        with self.server.session_lock:
            self.server.sessions[session] = time.monotonic() - 1
        self.assertEqual(self.raw_call('GET', '/api/dashboard/status', headers={'Cookie': cookie})[0], 401)

    def test_login_rate_limit(self):
        origin = f'https://127.0.0.1:{self.server.server_port}'
        headers = {'Origin': origin, 'Content-Type': 'application/x-www-form-urlencoded'}
        with self.server.session_lock: self.server.login_attempts.clear()
        try:
            for _ in range(8):
                self.assertEqual(self.raw_call('POST', '/dashboard/login', 'token=wrong', headers)[0], 401)
            self.assertEqual(self.raw_call('POST', '/dashboard/login', 'token=wrong', headers)[0], 429)
        finally:
            with self.server.session_lock: self.server.login_attempts.clear()

    def test_permissions_and_idempotent_setup(self):
        self.assertEqual(self.config.stat().st_mode & 0o777, 0o700)
        for name in ('token', 'key.pem', 'cert.pem'):
            self.assertEqual((self.config / name).stat().st_mode & 0o777, 0o600)
        before = [(self.config / n).read_bytes() for n in ('token', 'key.pem', 'cert.pem')]
        env = os.environ.copy(); env['STG_PHONE_DIR'] = str(self.config)
        subprocess.check_output(['sh', str(ROOT / 'backend/setup_phone.sh')], env=env)
        self.assertEqual(before, [(self.config / n).read_bytes() for n in ('token', 'key.pem', 'cert.pem')])
        self.assertNotIn(self.token, self.setup_output)

    def test_https_auth_and_browser_origin(self):
        self.assertEqual(self.call('GET', '/api/status', token='bad')[0], 401)
        self.assertEqual(self.call('GET', '/api/status', origin='https://example.com')[0], 403)
        self.assertEqual(self.call('GET', '/api/status')[0], 200)

    def test_post_and_wait_response(self):
        code, body = self.call('POST', '/api/detection/event?defer_analysis=true', event())
        self.assertEqual(code, 200)
        self.assertEqual(body['status']['signal'], 'WAIT')
        self.assertEqual(body['status']['detection']['asset'], 'EUR/USD')
        self.assertEqual(body['status']['detection']['status'], 'UNVERIFIED')
        self.assertEqual(body['status']['price']['status'], 'UNAVAILABLE')

    def test_invalid_and_oversized_requests(self):
        self.assertEqual(self.call('POST', '/api/detection/event', {'bad': 'data'})[0], 400)
        self.assertEqual(self.call('POST', '/api/detection/event', {'x': 'x' * 3000})[0], 400)

    def test_status_command_hides_token(self):
        result = subprocess.check_output(['python3', str(ROOT / 'backend/status_phone.py'),
                                          '--config-dir', str(self.config), '--port', str(self.server.server_port)], text=True)
        self.assertNotIn(self.token, result)
        self.assertEqual(json.loads(result)['status']['signal'], 'WAIT')

    def test_untrusted_certificate_is_rejected(self):
        with self.assertRaises(ssl.SSLCertVerificationError):
            self.call('GET', '/api/status', context=ssl.create_default_context())

    def test_binding_non_loopback_rejected(self):
        with self.assertRaises(ValueError): LocalServer(('0.0.0.0', 0), b'fake')


if __name__ == '__main__': unittest.main()
