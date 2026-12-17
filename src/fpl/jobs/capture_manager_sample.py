"""Capture public manager history/transfers/picks for the overall top N or a random sample.

Research tooling only (see ``docs/manager-transfer-behaviour.md``). Resumable: re-run the
same command to continue an interrupted capture. Keep ``--out-dir`` under the gitignored
``data/`` tree; it holds entry ids.

    python -m fpl.jobs.capture_manager_sample top --n 1000 --picks 11-15 \\
        --out-dir data/manager_sample/2026-27/top1000
    python -m fpl.jobs.capture_manager_sample random --n 2000 --seed 20261217 --picks 11-15 \\
        --out-dir data/manager_sample/2026-27/random2000-s20261217
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

from fpl.ingest.fpl_api import EgressBlockedError, FplApiClient
from fpl.ingest.manager_sample import ManagerSampleError, capture_manager_sample


def parse_gameweeks(text: str) -> list[int]:
    """``"11-15"`` or ``"11,13,15"`` (or empty) to a sorted list of gameweeks."""
    events: set[int] = set()
    for part in filter(None, (piece.strip() for piece in text.split(","))):
        low, sep, high = part.partition("-")
        start, stop = int(low), int(high) if sep else int(low)
        if not 1 <= start <= stop <= 38:
            raise ValueError(f"gameweek range {part!r} is outside 1..38")
        events.update(range(start, stop + 1))
    return sorted(events)


def main(argv: list[str] | None = None, *, client: FplApiClient | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("kind", choices=["top", "random"])
    parser.add_argument("--n", type=int, required=True, help="Entries to sample")
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--picks", default="", help="Gameweeks to capture picks for: 11-15")
    parser.add_argument("--seed", type=int, help="Required for a random sample")
    parser.add_argument(
        "--max-entry-id", type=int, help="Upper id for a random draw (default: total_players)"
    )
    args = parser.parse_args(argv)
    if args.kind == "random" and args.seed is None:
        parser.error("random sampling needs an explicit --seed")
    try:
        picks = parse_gameweeks(args.picks)
    except ValueError as error:
        parser.error(str(error))

    def progress(done: int, total: int) -> None:
        if done % 50 == 0 or done == total:
            print(f"{done}/{total} entries", flush=True)

    owned = client is None
    api = client or FplApiClient()
    try:
        summary = capture_manager_sample(
            api,
            args.out_dir,
            kind=args.kind,
            n=args.n,
            picks_events=picks,
            seed=args.seed,
            max_entry_id=args.max_entry_id,
            now=lambda: datetime.now(UTC),
            progress=progress,
        )
    except (EgressBlockedError, ManagerSampleError) as error:
        print(f"capture_manager_sample: {error}", file=sys.stderr)
        return 2
    finally:
        if owned:
            api.close()
    print(
        f"{summary.out_dir}: {summary.ok} ok, {summary.missing} missing, "
        f"{summary.error} error of {summary.requested} ({summary.fetched_this_run} fetched now)"
    )
    return 0 if summary.error == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
