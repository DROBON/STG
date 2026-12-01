import datetime as dt
import http.client
import json
import os
from pathlib import Path
import ssl
import subprocess
import tempfile
import threading
import time
import unittest

from backend.local_bridge import LocalServer, State, TTL

ROOT = Path(__file__).resolve().parents[2]


def event(asset='EUR/USD', kind='NORMAL', when=None, **extra):
    stamp = dt.datetime.fromtimestamp(time.time() if when is None else when, dt.timezone.utc).isoformat()
    return {'asset': asset, 'market_type': kind, 'timestamp': stamp, 'confidence': 0.75,
            'source': 'ACCESSIBILITY', 'quotex_foreground': True, 'status': 'DETECTED', **extra}


class StateTests(unittest.TestCase):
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
        cls.server.socket = context.wrap_socket(cls.server.socket, server_side=True)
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
