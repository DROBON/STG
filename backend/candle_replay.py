#!/usr/bin/env python3
"""Offline unverified candle replay; never a live signal or trading tool."""
import argparse
import datetime as dt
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
    p.add_argument('--strict-adapter', action='store_true', help='strictly validate adapter batches and run the full research engine')
    p.add_argument('--context-csv', type=Path, help='optional second historical CSV; source and timeframe remain unverified claims')
    p.add_argument('--context-period-seconds', type=int, help='timeframe claim for context CSV')
    args = p.parse_args()
    try:
        with args.csv.open('rb') as f:
            raw = f.read(100001)
        if len(raw) > 100000:
            raise ValueError('CSV too large')
        if (args.context_csv is None) != (args.context_period_seconds is None) or (args.context_csv is not None and not (args.dual_market_research or args.strict_adapter)):
            raise ValueError('context CSV and timeframe require research mode together')
        context_csv = None
        if args.context_csv is not None:
            with args.context_csv.open('rb') as f:
                context_raw = f.read(100001)
            if len(context_raw) > 100000:
                raise ValueError('context CSV too large')
            context_csv = context_raw.decode('utf-8-sig')
        if args.strict_adapter:
            if __package__:
                from .candle_adapters import LocalCsvAdapter, MarketScope, EvidenceState
                from .research_batch import replay_batch
            else:
                from candle_adapters import LocalCsvAdapter, MarketScope, EvidenceState
                from research_batch import replay_batch
            now = dt.datetime.now(dt.timezone.utc)
            scope = MarketScope(args.asset, args.market_type, args.period_seconds, args.account_context)
            first = LocalCsvAdapter(raw).fetch(scope, now=now)
            if first.state != EvidenceState.VALIDATED:
                raise ValueError('strict import rejected: ' + ', '.join(f'{issue.row}:{issue.code}' for issue in first.issues))
            secondary = None
            if args.context_csv is not None:
                context_scope = MarketScope(args.asset, args.market_type, args.context_period_seconds, args.account_context)
                secondary = LocalCsvAdapter(context_raw).fetch(context_scope, now=now)
                if secondary.state != EvidenceState.VALIDATED:
                    raise ValueError('strict context rejected: ' + ', '.join(f'{issue.row}:{issue.code}' for issue in secondary.issues))
            report = replay_batch(first, context=secondary, horizon_seconds=args.horizon_seconds, as_of=args.as_of)
        elif args.dual_market_research:
            if __package__:
                from .dual_market_research import analyze_research_csv
            else:
                from dual_market_research import analyze_research_csv
            report = analyze_research_csv(raw.decode('utf-8-sig'), args.asset, args.market_type, args.period_seconds, args.as_of,
                                          account_context=args.account_context, horizon_seconds=args.horizon_seconds,
                                          context_csv=context_csv, context_period_seconds=args.context_period_seconds)
        else:
            report = analyze_csv(raw.decode('utf-8-sig'), args.asset, args.market_type, args.period_seconds, args.as_of, account_context=args.account_context)
    except (OSError, UnicodeError, ValueError) as exc:
        p.error(str(exc))
    report['account_context'] = args.account_context
    report['account_verification'] = 'USER_CLAIM_UNVERIFIED'
    print(json.dumps(report, indent=2, ensure_ascii=True, allow_nan=False))


if __name__ == '__main__':
    main()
