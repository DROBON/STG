#!/usr/bin/env python3
"""Offline unverified candle replay; never a live signal or trading tool."""
import argparse
import json
from pathlib import Path
if __package__:
    from .candle_intelligence import analyze_csv
else:
    from candle_intelligence import analyze_csv


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('csv', type=Path)
    p.add_argument('--asset', required=True)
    p.add_argument('--market-type', choices=('NORMAL',), required=True)
    p.add_argument('--account-context', choices=('DEMO', 'REAL'), required=True, help='unverified user account-context claim')
    p.add_argument('--period-seconds', type=int, required=True)
    p.add_argument('--horizon-seconds', type=int, choices=(60, 180, 300, 900, 1800), default=300,
                   help='hypothetical research horizon, not a live prediction')
    p.add_argument('--as-of', required=True, help='timezone-aware replay cutoff')
    p.add_argument('--dual-market-research', action='store_true', help='use unverified NORMAL research (legacy flag); signals remain BLOCK')
    args = p.parse_args()
    try:
        with args.csv.open('rb') as f:
            raw = f.read(100001)
        if len(raw) > 100000:
            raise ValueError('CSV too large')
        if args.dual_market_research:
            if __package__:
                from .dual_market_research import analyze_research_csv
            else:
                from dual_market_research import analyze_research_csv
            report = analyze_research_csv(raw.decode('utf-8-sig'), args.asset, args.market_type, args.period_seconds, args.as_of,
                                          account_context=args.account_context, horizon_seconds=args.horizon_seconds)
        else:
            report = analyze_csv(raw.decode('utf-8-sig'), args.asset, args.market_type, args.period_seconds, args.as_of, account_context=args.account_context)
    except (OSError, UnicodeError, ValueError) as exc:
        p.error(str(exc))
    report['account_context'] = args.account_context
    report['account_verification'] = 'USER_CLAIM_UNVERIFIED'
    print(json.dumps(report, indent=2, ensure_ascii=True, allow_nan=False))


if __name__ == '__main__':
    main()
