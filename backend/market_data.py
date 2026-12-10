"""Optional external normal-FX research feed; NEVER a verified Quotex feed.

The server does not wire this adapter into live decisions. A matching symbol is
not evidence that another venue's prices match a broker, especially for OTC.
"""
import datetime as dt
import json
import math
import os
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

PAIR = re.compile(r'^[A-Z]{3}/[A-Z]{3}$')
INTERVALS = {'1min': 60, '5min': 300, '15min': 900}
MAX_BYTES = 512 * 1024


class FeedUnavailable(Exception):
    pass


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def parse_twelve_data(payload, pair, interval, now):
    """Validate provider identity, closed candles and freshness; no OTC support."""
    if not isinstance(pair, str) or not PAIR.fullmatch(pair) or not isinstance(interval, str) or interval not in INTERVALS:
        raise FeedUnavailable('unsupported market or interval')
    period = INTERVALS[interval]
    try:
        if not isinstance(payload, dict) or payload.get('status') == 'error':
            raise ValueError()
        meta = payload['meta']
        if not isinstance(meta, dict):
            raise ValueError()
        if meta['symbol'] != pair or meta['interval'] != interval:
            raise ValueError()
        if meta.get('exchange_timezone') != 'UTC':
            raise ValueError()
        rows = payload['values']
        if not isinstance(rows, list) or not rows or len(rows) > 500:
            raise ValueError()
        result = []
        seen = set()
        order = []
        for row in rows:
            if not isinstance(row, dict): raise ValueError()
            timestamp = dt.datetime.strptime(row['datetime'], '%Y-%m-%d %H:%M:%S').replace(tzinfo=dt.timezone.utc).timestamp()
            order.append(timestamp)
            if timestamp in seen or timestamp % period:
                raise ValueError()
            seen.add(timestamp)
            if any(isinstance(row[key], bool) or not isinstance(row[key], (str,int,float)) for key in ('open','high','low','close')):
                raise ValueError()
            values = [float(row[key]) for key in ('open', 'high', 'low', 'close')]
            op, high, low, close = values
            if not all(math.isfinite(x) and x > 0 for x in values) or high < max(op, low, close) or low > min(op, high, close):
                raise ValueError()
            if timestamp > now + 5:
                raise ValueError()
            # Omit the current incomplete bar, never infer its final close.
            if timestamp + period <= now:
                result.append({'timestamp': timestamp, 'open': op, 'high': high, 'low': low, 'close': close})
        # The provider normally returns newest first; either monotonic direction
        # is acceptable, but sorting must not conceal a shuffled response.
        if len(order) > 1 and not (all(a < b for a,b in zip(order,order[1:])) or all(a > b for a,b in zip(order,order[1:]))):
            raise ValueError()
        result.sort(key=lambda x: x['timestamp'])
        if any(b['timestamp'] - a['timestamp'] != period for a, b in zip(result, result[1:])):
            raise ValueError()  # No synthetic gap filling or silently discontinuous history.
        if not result or not math.isfinite(now) or not 0 <= now - (result[-1]['timestamp'] + period) <= 2 * period:
            raise ValueError()
        return {'source': 'Twelve Data', 'pair': pair, 'market_type': 'NORMAL',
                'broker_compatible': False, 'candles': result}
    except (KeyError, TypeError, ValueError, OverflowError):
        raise FeedUnavailable('provider response invalid, stale, or mismatched') from None


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result: raise ValueError('duplicate JSON member')
        result[key] = value
    return result


def fetch_twelve_data(pair, market_type, interval='1min', now=None):
    if market_type != 'NORMAL' or not isinstance(pair, str) or not PAIR.fullmatch(pair) or not isinstance(interval, str) or interval not in INTERVALS:
        raise FeedUnavailable('only explicit normal FX pairs are supported; OTC is unavailable')
    key = os.environ.get('TWELVE_DATA_API_KEY', '')
    if not key:
        raise FeedUnavailable('provider key not configured')
    query = urlencode({'symbol': pair, 'interval': interval, 'timezone': 'UTC', 'outputsize': 100, 'apikey': key})
    request = Request('https://api.twelvedata.com/time_series?' + query, headers={'Accept': 'application/json'})
    try:
        with build_opener(_NoRedirect).open(request, timeout=8) as response:
            raw = response.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError()
        payload = json.loads(raw, object_pairs_hook=_unique_object)
    except (HTTPError, URLError, OSError, TimeoutError, ValueError):
        # Never print the request URL, exception details, or key.
        raise FeedUnavailable('provider request failed') from None
    if now is None:
        now = dt.datetime.now(dt.timezone.utc).timestamp()
    return parse_twelve_data(payload, pair, interval, now)
