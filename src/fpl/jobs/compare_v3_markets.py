"""Compare one stored primary forecast with an offline JSON array of price sets."""

import argparse
import json
from pathlib import Path

from fpl.validate.v3_market_comparison import compare_markets


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--forecast", required=True, type=Path)
    parser.add_argument("--quotes", required=True, type=Path)
    parser.add_argument("--deadline", required=True, help="Official origin deadline in UTC")
    parser.add_argument("--recorded-at", required=True, help="Original recording time in UTC")
    args = parser.parse_args(argv)
    try:
        report = compare_markets(
            args.forecast.read_bytes(),
            args.quotes.read_bytes(),
            deadline=args.deadline,
            recorded_at=args.recorded_at,
        )
        print(json.dumps(report, sort_keys=True, allow_nan=False))
    except (OSError, ValueError, OverflowError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
