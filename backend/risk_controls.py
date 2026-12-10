"""Local, non-automated personal risk and manual calendar preview.

All inputs are user claims, not source verification. This module never issues a
signal, verifies an account outcome, places an order, or asserts news coverage.
"""
import csv
import datetime as dt
from decimal import Decimal, InvalidOperation, ROUND_FLOOR, localcontext
import io
import re

if __package__:
    from .candle_intelligence import PERSONAL_FOREX_CANDIDATES
else:
    from candle_intelligence import PERSONAL_FOREX_CANDIDATES
PAIR = re.compile(r'^[A-Z]{3}/[A-Z]{3}$')
FIELDS = {'timestamp', 'currency', 'impact', 'title'}


def _number(value, maximum, *, allow_zero=True):
    if isinstance(value, bool) or not isinstance(value, (str, int, float)) or len(str(value)) > 32:
        raise ValueError('invalid numeric input')
    try:
        x = Decimal(str(value))
        if not x.is_finite() or x < 0 or (not allow_zero and x == 0) or x > maximum or x.as_tuple().exponent < -12:
            raise ValueError('numeric input out of bounds')
        return x
    except InvalidOperation as exc:
        raise ValueError('invalid numeric input') from exc


def _time(value):
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError('invalid timestamp')
    try:
        t = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
        if t.tzinfo is None or t.utcoffset() is None:
            raise ValueError('timezone required')
        return t.astimezone(dt.timezone.utc)
    except (OverflowError, ValueError) as exc:
        raise ValueError('invalid timestamp or missing timezone') from exc


def parse_manual_calendar(text):
    """CSV with explicit timezone, max 250 events; no completeness claim."""
    if not isinstance(text, str) or len(text.encode('utf-8')) > 32768:
        raise ValueError('calendar too large')
    reader = csv.DictReader(io.StringIO(text, newline=''))
    if not reader.fieldnames or len(reader.fieldnames) != len(FIELDS) or set(reader.fieldnames) != FIELDS:
        raise ValueError('invalid calendar columns')
    events = []
    for row in reader:
        if len(events) >= 250 or None in row or not all(isinstance(row[k], str) for k in FIELDS):
            raise ValueError('invalid or oversized calendar')
        title, currency, impact = row['title'], row['currency'], row['impact']
        if (not 1 <= len(title) <= 100 or any(ord(ch) < 32 or ord(ch) == 127 for ch in title) or
                re.fullmatch(r'[A-Z]{3}', currency) is None or impact not in ('LOW', 'MEDIUM', 'HIGH')):
            raise ValueError('invalid calendar event')
        events.append({'timestamp':_time(row['timestamp']).isoformat(), 'currency':currency,
                       'impact':impact, 'title':title, 'source':'MANUAL_UNVERIFIED'})
    return events


def preview(*, account_context, market_type, asset, calendar_csv, now, before_minutes, after_minutes,
            balance, risk_percent, max_risk_percent, loss_per_unit, daily_loss, daily_loss_limit,
            consecutive_losses, loss_limit, cooldown_remaining_minutes):
    """Strict manual preview. Clear means no triggered limit, never clearance to trade."""
    if (account_context not in ('DEMO', 'REAL') or market_type != 'NORMAL' or
            not isinstance(asset, str) or PAIR.fullmatch(asset) is None or asset not in PERSONAL_FOREX_CANDIDATES):
        raise ValueError('account or real forex claim required')
    if any(type(v) is not int or not 0 <= v <= 1440 for v in (before_minutes, after_minutes, cooldown_remaining_minutes)):
        raise ValueError('invalid time window')
    if any(type(v) is not int or not 0 <= v <= 1000 for v in (consecutive_losses, loss_limit)) or loss_limit == 0:
        raise ValueError('invalid loss streak')
    now = _time(now)
    amount = _number(balance, Decimal('1000000000000'), allow_zero=False)
    risk = _number(risk_percent, Decimal('100'), allow_zero=False)
    cap = _number(max_risk_percent, Decimal('100'), allow_zero=False)
    per_unit = _number(loss_per_unit, Decimal('1000000000000'), allow_zero=False)
    loss = _number(daily_loss, Decimal('1000000000000'))
    loss_cap = _number(daily_loss_limit, Decimal('1000000000000'), allow_zero=False)
    if not isinstance(calendar_csv, str):
        raise ValueError('invalid calendar')
    events = parse_manual_calendar(calendar_csv) if calendar_csv else []
    currencies = set(asset.split('/'))
    # delta = event time - now: past uses after_minutes, future uses before_minutes.
    relevant = [e for e in events if e['currency'] in currencies and e['impact'] == 'HIGH' and
                -after_minutes * 60 <= (_time(e['timestamp']) - now).total_seconds() <= before_minutes * 60]
    reasons = []
    if risk > cap: reasons.append('MAX_RISK_EXCEEDED')
    if loss >= loss_cap: reasons.append('DAILY_LOSS_LIMIT')
    if consecutive_losses >= loss_limit: reasons.append('LOSS_STREAK_LIMIT')
    if cooldown_remaining_minutes > 0: reasons.append('COOLDOWN_ACTIVE')
    if relevant: reasons.append('MANUAL_HIGH_IMPACT_EVENT')
    with localcontext() as ctx:
        ctx.prec = 50
        budget = amount * risk / Decimal(100)
        units = (budget / per_unit).to_integral_value(rounding=ROUND_FLOOR)
    return {'decision':'BLOCK' if reasons else 'WAIT', 'account_context':account_context,
            'market_type_claim':'NORMAL', 'asset_claim':asset, 'classification':'USER_CLAIM_UNVERIFIED',
            'news_status':'MANUAL_EVENT_RISK' if relevant else 'NEWS_DATA_UNAVAILABLE',
            'news_coverage':'UNKNOWN', 'matching_events':relevant, 'risk_reasons':reasons,
            'position_calculator':{'risk_budget':format(budget, 'f'), 'max_units_floor':format(units, 'f'),
                                   'assumption':'User-provided loss per unit; excludes spread, slippage and fees.'},
            'limitations':'Manual claims are not verified account data, complete news coverage, a signal or permission to trade.'}
