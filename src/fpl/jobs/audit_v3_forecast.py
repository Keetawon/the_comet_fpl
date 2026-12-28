"""Read-only Comet V3.1 forecast-copy audit."""

import argparse
import json
import sys
from pathlib import Path

from fpl.validate.v3_forecast_audit import audit_forecast


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog=(
            "Comparison JSON contains original (run_id, artifact_sha256, recorded_at, "
            "official_deadline) and copy (run_id of original, season, origin_gw, as_of, role, "
            "bootstrap_payload_sha256, bootstrap_known_at, bootstrap_next_gw, "
            "schedule_capture_ids, rows). Include every player-gameweek with gw, code, "
            "fixture_ids, raw_xp and adjusted_xp. Use UTC ISO timestamps and lowercase hashes. "
            "Exit 0 for matched, 1 for invalid or incomplete, 2 for input errors."
        ),
    )
    parser.add_argument("--forecast", type=Path, required=True, help="Prospective JSONL")
    parser.add_argument("--comparison", type=Path, required=True, help="Copy evidence JSON")
    args = parser.parse_args(argv)
    try:
        report = audit_forecast(args.forecast.read_bytes(), args.comparison.read_bytes())
        print(json.dumps(report, sort_keys=True, allow_nan=False))
    except (OSError, ValueError, OverflowError) as exc:
        print(f"Forecast audit input error: {exc}", file=sys.stderr)
        return 2
    return 0 if report["status"] == "matched" else 1


if __name__ == "__main__":
    raise SystemExit(main())
