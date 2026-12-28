"""Add venue comparisons to a fresh local dashboard copy."""

import argparse
import json
import sys
from pathlib import Path

import duckdb

from fpl.publish.v31_matchup_copy import build_matchup_copy


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("dashboard", "forecast", "database", "archive", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = build_matchup_copy(**vars(args))
    except (
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        IndexError,
        OverflowError,
        OSError,
        RuntimeError,
        EOFError,
        duckdb.Error,
    ) as exc:
        print(
            f"Matchup copy failed ({type(exc).__name__}). Check the primary forecast, "
            "original database, archive and dashboard. Choose a new output outside the sources.",
            file=sys.stderr,
        )
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
