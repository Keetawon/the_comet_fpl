"""Add verified V3 deadline monitoring to a fresh local dashboard copy."""

import argparse
import json
import sys
from pathlib import Path

import duckdb
import polars as pl

from fpl.publish.v31_monitor_copy import build_monitor_copy


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("dashboard", "bi", "forecast", "database", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--history", type=Path, nargs="+", default=[])
    args = parser.parse_args(argv)
    try:
        result = build_monitor_copy(**vars(args))
    except (
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        IndexError,
        OverflowError,
        OSError,
        RuntimeError,
        duckdb.Error,
        pl.exceptions.PolarsError,
    ) as exc:
        if isinstance(exc, OSError):
            hint = "Check input paths, write permissions and free space."
        elif isinstance(exc, duckdb.Error):
            hint = "Check that the original forecast database is a checkpointed copy."
        elif isinstance(exc, (pl.exceptions.PolarsError, RuntimeError)):
            hint = "Verify the BI and dashboard manifests, schemas and table hashes."
        else:
            hint = (
                "Use a new output outside both inputs and verify that the dashboard, "
                "BI, primary forecast and original database belong to the same run."
            )
        print(f"Monitor copy failed ({type(exc).__name__}). {hint}", file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
