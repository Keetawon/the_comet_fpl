"""Aggregate manager transfer behaviour per gameweek from one or more manager-sample captures.

Writes a single JSON summary of shares, net moves, sets, chips, free transfers and timing.
It names players by season-scoped element id and label, never an entry id, so the output
can be shared where the captures cannot.

    python -m fpl.jobs.summarise_manager_transfers --gw-from 11 --gw-to 15 \\
        --capture top1000=data/manager_sample/2026-27/top1000 \\
        --capture random=data/manager_sample/2026-27/random2000-s20261217 \\
        --output data/manager_sample/2026-27/summary_gw11_15.json
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from fpl.ingest.manager_sample import ManagerSampleError, load_capture, write_json_atomic
from fpl.transform.manager_transfers import (
    ManagerSeason,
    extract_manager,
    game_from_capture,
    summarise_group,
)

#: Gameweeks before the window that still count towards "active" (made a move or chip).
ACTIVE_LOOKBACK = 5


def summarise_captures(
    captures: list[tuple[str, Path]], gw_from: int, gw_to: int, *, top_k: int = 10
) -> dict[str, Any]:
    gameweeks = list(range(gw_from, gw_to + 1))
    active_from = max(2, gw_from - ACTIVE_LOOKBACK)
    seasons: set[str] = set()
    groups: dict[str, Any] = {}
    sources: dict[str, Any] = {}
    for name, path in captures:
        game, manifest, records = load_capture(path)
        context = game_from_capture(game)
        seasons.add(context.season)
        managers: list[ManagerSeason] = []
        for record in records:
            season = extract_manager(record, gameweeks, context, active_from=active_from)
            if season is not None and season.gameweeks:
                managers.append(season)
        statuses = {
            status: sum(1 for r in records if r["status"] == status)
            for status in ("ok", "missing", "error")
        }
        sources[name] = {
            "params": manifest["params"],
            "requested": manifest["requested"],
            "records": statuses,
            "managers_in_window": len(managers),
            "manifest_sha256": manifest["sha256"],
        }
        groups[name] = summarise_group(managers, gameweeks, context, top_k=top_k)
        if manifest["params"]["kind"] == "random":
            active = [m for m in managers if m.active]
            groups[f"{name}_active"] = summarise_group(active, gameweeks, context, top_k=top_k)
    if len(seasons) != 1:
        raise ManagerSampleError(f"captures span several seasons: {sorted(seasons)}")
    return {
        "schema_version": 1,
        "season": seasons.pop(),
        "gameweeks": gameweeks,
        "active_definition": f"a transfer or chip in GW{active_from}-GW{gw_to}",
        "sources": sources,
        "groups": groups,
    }


def _capture_arg(text: str) -> tuple[str, Path]:
    name, sep, path = text.partition("=")
    if not sep or not name or not path:
        raise argparse.ArgumentTypeError("expected NAME=PATH")
    return name, Path(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--capture", type=_capture_arg, action="append", required=True)
    parser.add_argument("--gw-from", type=int, required=True)
    parser.add_argument("--gw-to", type=int, required=True)
    parser.add_argument("--top-k", type=int, default=10)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    if not 1 <= args.gw_from <= args.gw_to <= 38:
        parser.error("need 1 <= --gw-from <= --gw-to <= 38")
    names = [name for name, _ in args.capture]
    if len(set(names)) != len(names):
        parser.error("capture names must be unique")
    try:
        summary = summarise_captures(args.capture, args.gw_from, args.gw_to, top_k=args.top_k)
    except (ManagerSampleError, FileNotFoundError) as error:
        print(f"summarise_manager_transfers: {error}", file=sys.stderr)
        return 2
    write_json_atomic(args.output, summary)
    print(f"wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
