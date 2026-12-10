#!/usr/bin/env python3
"""Check the local phone bridge without printing its API token."""
import argparse
import http.client
import json
from pathlib import Path
import ssl
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--config-dir', type=Path, default=Path.home() / '.stg-phone')
    args = parser.parse_args()
    try:
        token = (args.config_dir / 'token').read_text().strip()
        context = ssl.create_default_context(cafile=str(args.config_dir / 'cert.pem'))
        conn = http.client.HTTPSConnection('127.0.0.1', args.port, context=context, timeout=3)
        try:
            conn.request('GET', '/api/status', headers={'X-Local-Token': token})
            response = conn.getresponse()
            body = response.read(65537)
            if len(body) > 65536:
                raise ValueError('status response too large')
            data = json.loads(body)
            if response.status != 200:
                raise RuntimeError('server rejected the status request')
        finally:
            conn.close()
        print(json.dumps(data, indent=2, ensure_ascii=False))
    except (OSError, ValueError, RuntimeError) as exc:
        print('Local bridge unavailable or TLS/authentication failed:', type(exc).__name__, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
