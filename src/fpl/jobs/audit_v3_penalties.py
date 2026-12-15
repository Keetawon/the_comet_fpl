"""Audit penalty evidence in the original database of a saved primary V3 forecast."""

import argparse
import json
import sys
from pathlib import Path

import duckdb

from fpl.validate.v3_penalty_audit import AuditInputError, audit_penalties


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--forecast", type=Path, required=True)
    parser.add_argument("--database", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        report = audit_penalties(args.forecast.read_bytes(), args.database)
        print(json.dumps(report, sort_keys=True, allow_nan=False))
    except AuditInputError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except (OSError, ValueError, OverflowError, RecursionError, duckdb.Error) as exc:
        print(f"Cannot validate penalty audit inputs ({type(exc).__name__})", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
