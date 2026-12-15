"""Explain the availability overlay in one saved primary V3 forecast."""

import argparse
import json
import sys
from pathlib import Path

from pydantic import ValidationError

from fpl.validate.v3_fixture_availability import audit_availability


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--forecast", type=Path, required=True, help="Prospective JSONL")
    parser.add_argument("--bootstrap", type=Path, help="Original raw bootstrap JSON")
    parser.add_argument("--evidence", type=Path, help="Caller-supplied v3.1-suspensions JSON")
    parser.add_argument("--code", type=int, help="Stable player code")
    args = parser.parse_args(argv)
    try:
        report = audit_availability(
            args.forecast.read_bytes(),
            args.bootstrap.read_bytes() if args.bootstrap else None,
            args.evidence.read_bytes() if args.evidence else None,
            code=args.code,
        )
        print(json.dumps(report, allow_nan=False, sort_keys=True))
    except ValidationError as exc:
        error = exc.errors(include_input=False)[0]
        print(f"Invalid field {error['loc']}: {error['msg']}", file=sys.stderr)
        return 2
    except (OSError, ValueError, OverflowError, RecursionError) as exc:
        print(f"Availability input error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
