"""Export V3.1 injury follow-up and optional later cases with separate lineup scenarios."""

import argparse
import csv
import hashlib
import json
import math
from datetime import date
from pathlib import Path

from scripts.v31_injury_coverage import Row
from scripts.v31_minutes_review import POOL, POOL_VERSION, read_paired_report
from scripts.v31_recovery import BANDS, CUTOFF, THROUGH, band, follow_up, rates
from scripts.v31_recovery_history import load_history
from scripts.v31_return_review import _cell, summarize

from fpl.validate.v3_evidence_input import utc_instant
from fpl.validate.v3_fixture_availability import _LONDON

_FIELDS = ("p_start", "p_sub", "p_play", "p60", "minutes")


def _scenario(arm: Row, active: bool, draws: int) -> Row:
    counts = arm["counts"]
    n = counts["available_trials"]
    metrics = arm["conditional"]
    if n != (draws if active else 0) or (metrics is None) != (n == 0):
        raise ValueError("conditional trial support disagrees with assumed availability")
    result = {"if_fit_trials": n}
    if n:
        start, sub, sixty, total = (
            counts[k] for k in ("starts", "sub_appearances", "sixty_plus", "total_minutes")
        )
        played = start + sub
        short = played - sixty
        if (
            counts["draws"] != draws
            or any(type(v) is not int or v < 0 for v in (n, start, sub, sixty, total))
            or not sixty <= played <= draws
            or not 60 * sixty + short <= total <= 90 * sixty + 59 * short
        ):
            raise ValueError("inconsistent scenario counts")
        for k, num in zip(_FIELDS, (start, sub, played, sixty, total), strict=True):
            if not all(
                math.isclose(obj[k], num / n, rel_tol=0, abs_tol=1e-12)
                for obj in (metrics, arm["decision"])
            ):
                raise ValueError("unverified conditional minutes")
    for k in _FIELDS:
        result["if_fit_" + k] = metrics[k] if n else None
    return result


def cases(report: Row, rows: list[Row]) -> list[Row]:
    """Attach reference group frequencies alongside the separate if-fit experiment."""
    if (
        report["version"] != POOL_VERSION
        or report["season"] != "2026-27"
        or report["gw_from"] != 16
        or not 17 <= report["gw_to"] <= 20
        or utc_instant(report["as_of"]) <= CUTOFF
    ):
        raise ValueError("expected later GW16 V3.1 forward pool replay")
    _, per_leg = summarize(report)
    legs = {(leg["fixture"], leg["code"]): leg for leg in report["legs"]}
    scope = report["injury_return"]
    result = []
    for r in per_leg:
        if r["gw"] == report["gw_from"] or r["injury_screen"] != "included":
            continue
        code = r["code"]
        leg = legs[r["fixture"], code]
        kickoff = utc_instant(leg["audit"]["kickoff"])
        day = kickoff.astimezone(_LONDON).date()
        offset = (day - date.fromisoformat(r["advisory_date"])).days
        if (
            scope not in ("all", code)
            or day.isoformat() != r["uk_date"]
            or kickoff <= utc_instant(report["as_of"])
            or r["status"] != "i"
            or r["input_availability"] != 0
            or bool(r["early_flag_changed"]) != (offset > 0)
        ):
            raise ValueError("case date, scope or flag mismatch")
        timing = band(offset)
        ref = rates([v for v in rows if v["band"] == timing], exclude_code=code)
        row = {
            key: r[key]
            for key in (
                "player",
                "code",
                "club",
                "position",
                "gw",
                "fixture",
                "opponent",
                "venue",
                "uk_date",
                "advisory_date",
            )
        }
        row.update(
            offset=offset,
            band=timing,
            reference_n=ref["played"]["n"],
            reference_status_n=ref["listed"]["n"],
            reference_when_listed_n=ref["started_when_listed"]["n"],
            reference_previous_minutes_n=ref["at_previous_minutes"]["n"],
        )
        for field in (
            "listed",
            "played",
            "started",
            "sub",
            "sixty",
            "at_previous_minutes",
            "played_when_listed",
            "started_when_listed",
            "sub_when_listed",
            "sixty_when_listed",
        ):
            row["reference_" + field] = ref[field]["rate"]
        arm = leg["variants"][POOL + "_if_fit_after_notice"]
        row.update(
            scenario="joint" if scope == "all" else "isolated",
            **_scenario(arm, offset > 0, report["draws"]),
            run_id=report["run_id"],
        )
        result.append(row)
    return sorted(result, key=lambda r: (r["player"], r["code"], r["uk_date"], r["fixture"]))


def _table(path: Path, rows: list[Row]) -> None:
    if not rows:
        raise ValueError(f"empty {path.name}")
    with path.open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(rows[0])
        for row in rows:
            writer.writerow([_cell(row[k]) for k in rows[0]])


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--daily", type=Path, required=True)
    parser.add_argument("--history", type=Path, required=True)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    out = args.output_dir
    if out.exists():
        raise FileExistsError(out)
    history = load_history(args.history, as_of=CUTOFF, through_gw=THROUGH)
    meta, rows = follow_up(args.daily, history, as_of=CUTOFF, through_gw=THROUGH)
    if not rows:
        raise ValueError("no dated matches")
    bands = {b: rates([r for r in rows if r["band"] == b]) for b in BANDS}
    summary: Row = {
        "version": "comet_v3.1_recovery_reference_1",
        "season": "2026-27",
        "scope": "descriptive_only",
        "archive": meta,
        "bands": bands,
        "unique_players": len({r["code"] for r in rows}),
        "observations": len(rows),
        "sources_sha256": {
            name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
            for name in (
                "v31_recovery.py",
                "v31_recovery_history.py",
                "v31_injury_coverage.py",
                "v31_recovery_review.py",
            )
        },
    }
    tables = {
        "observations": rows,
        "rates": [
            {"band": b, "metric": k, **v}
            for b in BANDS
            for k, v in bands[b].items()
            if isinstance(v, dict)
        ],
    }
    if args.report:
        report = read_paired_report(args.report)
        tables["cases"] = cases(report, rows)
        if not tables["cases"]:
            raise ValueError("no eligible cases")
        summary["replay"] = {
            k: report[k]
            for k in (
                "run_id",
                "forecast_sha256",
                "bootstrap_sha256",
                "as_of",
                "created_at",
                "deadline",
                "gw_from",
                "gw_to",
                "draws",
                "injury_return",
                "version",
            )
        }
    out.mkdir(exist_ok=False, parents=True)
    for name, table in tables.items():
        _table(out / (name + ".csv"), table)
    summary["table_sha256"] = {
        k: hashlib.sha256((out / (k + ".csv")).read_bytes()).hexdigest() for k in tables
    }
    with (out / "summary.json").open("x", encoding="utf-8") as f:
        json.dump(summary, f, sort_keys=True, indent=2, allow_nan=False)
        f.write("\n")
    print(
        f"Descriptive only. {len(rows)} observations, {len(tables.get('cases', []))} later cases."
    )


if __name__ == "__main__":
    main()
