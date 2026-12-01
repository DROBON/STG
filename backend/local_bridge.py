#!/usr/bin/env python3
"""Phone-local, WAIT-only bridge. No feed, broker price, strategy, or trades.

This is a small replacement for the unavailable earlier backend, not the former
analysis engine. It listens only on IPv4 loopback and requires a bearer token and
TLS. Market observations remain unverified and are kept in memory briefly.
"""
import argparse
import datetime as dt
import hmac
import json
import math
import os
from pathlib import Path
import re
import ssl
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

PAIR = re.compile(r"^[A-Z]{3}/[A-Z]{3,4}$")
MAX_BODY = 2048
TTL = 15


class State:
    def __init__(self):
        self.lock = threading.Lock()
        self.event = None
        self.last_timestamp = 0.0
        self.generation = 0

    def update(self, event, now=None):
        now = time.time() if now is None else now
        if not isinstance(event, dict):
            raise ValueError('invalid event')
        stamp = event.get('timestamp')
        try:
            if not isinstance(stamp, str) or len(stamp) > 40:
                raise ValueError('invalid timestamp')
            parsed = dt.datetime.fromisoformat(stamp.replace('Z', '+00:00'))
            if parsed.tzinfo is None:
                raise ValueError('missing timezone')
            timestamp = parsed.timestamp()
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError('invalid timestamp') from exc
        # Never let future data poison the watermark.
        if not math.isfinite(timestamp) or timestamp > now + 5 or timestamp < now - TTL:
            raise ValueError('stale or future event')
        confidence = event.get('confidence')
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not math.isfinite(confidence) or not 0 <= confidence <= 1:
            raise ValueError('invalid confidence')
        if event.get('source') != 'ACCESSIBILITY' or not isinstance(event.get('quotex_foreground'), bool):
            raise ValueError('invalid source')
        asset, market_type = event.get('asset'), event.get('market_type')
        recognized = (event['quotex_foreground'] and event.get('status') == 'DETECTED' and
                      isinstance(asset, str) and bool(PAIR.fullmatch(asset)) and market_type in ('NORMAL', 'OTC'))
        if not recognized:
            asset, market_type = '', 'UNKNOWN'
        with self.lock:
            if timestamp < self.last_timestamp:
                raise ValueError('out-of-order event')
            self.last_timestamp = timestamp
            previous = (self.event['asset'], self.event['market_type']) if self.event else ('', 'UNKNOWN')
            if previous != (asset, market_type):
                self.generation += 1
            self.event = {'asset': asset, 'market_type': market_type, 'timestamp': timestamp,
                          'confidence': confidence if recognized else 0.0}
            return self._status(now)

    def status(self, now=None):
        with self.lock:
            return self._status(time.time() if now is None else now)

    def _status(self, now):
        event = self.event
        fresh = bool(event and -5 <= now - event['timestamp'] <= TTL)
        asset = event['asset'] if fresh else ''
        kind = event['market_type'] if fresh else 'UNKNOWN'
        reason = ('OTC DATA UNAVAILABLE — SIGNALS DISABLED' if kind == 'OTC' else
                  'NO VERIFIED BROKER PRICE OR LIVE FEED' if asset else 'MARKET UNKNOWN OR STALE')
        return {'state': 'WAIT', 'signal': 'WAIT', 'reason': reason,
                'generation': self.generation,
                'detection': {'asset': asset, 'market_type': kind,
                              'status': 'UNVERIFIED' if asset else ('STALE' if event and not fresh else 'UNKNOWN')},
                'data_status': {'connected': False, 'fresh': False, 'source': '', 'status': 'UNAVAILABLE'},
                'price': {'value': None, 'status': 'UNAVAILABLE'}}


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, address, token, state=None):
        if address[0] != '127.0.0.1':
            raise ValueError('loopback only')
        super().__init__(address, Handler)
        self.token = token
        self.state = state or State()


class Handler(BaseHTTPRequestHandler):
    server_version = 'STG-Local/1'
    sys_version = ''
    def setup(self):
        super().setup()
        self.connection.settimeout(5)

    def log_message(self, *_args):
        pass  # Never log tokens, raw observations or URLs.

    def reply(self, status, data):
        body = json.dumps(data, ensure_ascii=True, separators=(',', ':')).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def authorized(self):
        if self.headers.get('Origin') is not None:
            self.reply(403, {'error': 'browser origin not allowed'})
            return False
        token = self.headers.get('X-Local-Token', '')
        if not hmac.compare_digest(token.encode('utf-8'), self.server.token):
            self.reply(401, {'error': 'unauthorized'})
            return False
        return True

    def do_GET(self):
        if not self.authorized(): return
        if urlsplit(self.path).path != '/api/status':
            self.reply(404, {'error': 'not found'}); return
        self.reply(200, {'status': self.server.state.status()})

    def do_POST(self):
        if not self.authorized(): return
        if urlsplit(self.path).path != '/api/detection/event':
            self.reply(404, {'error': 'not found'}); return
        try:
            length = int(self.headers.get('Content-Length', '-1'))
            if not 0 < length <= MAX_BODY or self.headers.get('Transfer-Encoding'):
                raise ValueError('invalid size')
            event = json.loads(self.rfile.read(length).decode('utf-8'))
            status = self.server.state.update(event)
        except (ValueError, UnicodeError, json.JSONDecodeError):
            self.reply(400, {'error': 'invalid observation'}); return
        self.reply(200, {'status': status})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--config-dir', type=Path, default=Path.home() / '.stg-phone')
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error('port must be 1024..65535')
    token = (args.config_dir / 'token').read_bytes().strip()
    if len(token) < 32 or len(token) > 256 or any(c < 33 or c > 126 for c in token):
        raise SystemExit('Invalid local token. Run backend/setup_phone.sh first.')
    server = LocalServer(('127.0.0.1', args.port), token)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(str(args.config_dir / 'cert.pem'), str(args.config_dir / 'key.pem'))
    server.socket = context.wrap_socket(server.socket, server_side=True)
    print(f'STG local bridge on https://127.0.0.1:{args.port} — WAIT only', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
