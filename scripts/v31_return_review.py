"""Export local injury scenarios and conditional minutes without changing a forecast."""

import argparse
import csv
import math
from collections import defaultdict
from pathlib import Path
from typing import Any

from scripts.v31_minutes_review import POOL, POOL_VERSION, XI, read_paired_report

from fpl.validate.v3_evidence_input import utc_instant

type Row = dict[str, Any]
_WINDOWS = {"early": "if_fit_after_notice", "late": "if_fit_one_later"}
_FIELDS = ("xp", "minutes", "p_start", "p_sub", "p_play", "p60")


def summarize(report: Row) -> tuple[list[Row], list[Row]]:
    """Keep decision quantities separate from the control's conditional trial means."""
    pooled = report["version"] == POOL_VERSION
    if (
        report["version"] not in ("comet_v3.1_injury_returns_1", POOL_VERSION)
        or "injury_screen" not in report
    ):
        raise ValueError("expected an injury replay")
    weeks = {(w["gw"], w["code"]): w for w in report["weeks"]}
    expected = {(f, c) for (_, c), w in weeks.items() for f in w["fixtures"]}
    first = report["gw_from"]
    later: dict[int, list[Row]] = defaultdict(list)
    per_leg: list[Row] = []
    screen = report["injury_screen"]
    labels = report["scenarios"]
    planned: dict[str, set[tuple[int, int]]] = {label: set() for label in _WINDOWS.values()}
    seen: set[int] = set()
    ordered = sorted(
        report["legs"], key=lambda v: (utc_instant(v["audit"]["kickoff"]), v["fixture"], v["code"])
    )
    for leg in ordered:
        f, code, gw = leg["fixture"], leg["code"], leg["gw"]
        w = weeks[gw, code]
        if (f, code) not in expected or f not in w["fixtures"]:
            raise ValueError("duplicate or unexpected leg")
        expected.remove((f, code))
        base = leg["variants"][XI]
        info = w["audit"]
        day = leg["audit"]["league_date"]
        row = {
            "code": code,
            "player": w["name"],
            "club": report["teams"][str(leg["team_code"])],
            "position": w["position"],
            "gw": gw,
            "fixture": f,
            "uk_date": day,
            "venue": "H" if leg["home"] else "A",
            "opponent": report["teams"][str(leg["audit"]["opponent_code"])],
            "status": info["availability_status"],
            "advisory_date": info["notice_date"],
            "injury_screen": screen.get(str(code)),
            "input_availability": base["availability"],
            "available_trials": base["counts"]["available_trials"],
        }
        if (
            row["injury_screen"] == "included"
            and gw > first
            and leg["audit"]["date_relation"] == "after"
        ):
            if (
                row["status"] != "i"
                or base["availability"] != 0
                or not info["notice_date"]
                or day <= info["notice_date"]
            ):
                raise ValueError("inconsistent injury input")
            planned["if_fit_after_notice"].add((f, code))
            if code in seen:
                planned["if_fit_one_later"].add((f, code))
            seen.add(code)
        values = {"baseline": base["decision"], "conditional": base["conditional"]}
        if pooled:
            values["pool_baseline"] = leg["variants"][POOL]["decision"]
        for prefix, label in _WINDOWS.items():
            key = XI + "_" + label
            variant = leg["variants"][key] if label in labels else base
            changed = (f, code) in planned[label]
            if (
                variant["source"] != (key if changed else "original_bootstrap")
                or variant["availability"] != (1 if changed else base["availability"])
                or (gw == first and variant != base)
            ):
                raise ValueError("unexpected return or control")
            row[prefix + "_flag_changed"] = int(changed)
            values[prefix] = variant["decision"]
            if pooled:
                pool_key = POOL + "_" + label if label in labels else POOL
                candidate = leg["variants"].get(pool_key)
                if (
                    not candidate
                    or candidate["source"] != (pool_key if changed else "original_bootstrap")
                    or candidate["availability"] != variant["availability"]
                    or (gw == first and candidate != leg["variants"][POOL])
                ):
                    raise ValueError("unpaired pool return")
                values["pool_" + prefix] = candidate["decision"]
            prior = leg["variants"]["timed_lineup"]
            paired = leg["variants"]["timed_lineup_" + label] if label in labels else prior
            if (
                prior["availability"] != base["availability"]
                or paired["availability"] != variant["availability"]
                or (gw == first and paired != prior)
            ):
                raise ValueError("unpaired prior lineup control")
            for metric in ("xp", "minutes"):
                row[prefix + "_prior_xi_delta_" + metric] = (
                    paired["decision"][metric] - prior["decision"][metric]
                )
        for prefix, metrics in values.items():
            for field in _FIELDS:
                row[prefix + "_" + field] = None if metrics is None else metrics[field]
        per_leg.append(row)
        if gw > first:
            later[code].append(row)
    if expected or {str(c) for c in seen} != {c for c, v in screen.items() if v == "included"}:
        raise ValueError("missing player leg or return")
    if labels != {k: [list(pair) for pair in sorted(v)] for k, v in planned.items() if v}:
        raise ValueError("inconsistent injury scenario coverage")

    totals = []
    for rows in later.values():
        total = {
            k: rows[0][k]
            for k in (
                "code",
                "player",
                "club",
                "position",
                "status",
                "advisory_date",
                "injury_screen",
                "input_availability",
            )
        }
        total.update(gw_from=first + 1, gw_to=report["gw_to"], later_fixtures=len(rows))
        prefixes: tuple[str, ...] = ("baseline", "early", "late", "conditional")
        if pooled:
            prefixes += ("pool_baseline", "pool_early", "pool_late")
        for prefix in prefixes:
            for field in _FIELDS:
                data = [r[prefix + "_" + field] for r in rows]
                title = {
                    "p_start": "starts",
                    "p_sub": "sub_appearances",
                    "p_play": "appearances",
                    "p60": "games_60_plus",
                }.get(field, field)
                total[prefix + "_" + title] = None if None in data else math.fsum(data)
            if prefix in _WINDOWS:
                total[prefix + "_fixtures_changed"] = sum(r[prefix + "_flag_changed"] for r in rows)
                for metric in ("xp", "minutes"):
                    total[prefix + "_delta_" + metric] = (
                        total[prefix + "_" + metric] - total["baseline_" + metric]
                    )
                    # Both comparisons use each lineup method's own unchanged control.
                    key = prefix + "_prior_xi_delta_" + metric
                    total[key] = math.fsum(r[key] for r in rows)
                    total[prefix + "_forward_rule_delta_" + metric] = (
                        total[prefix + "_delta_" + metric] - total[key]
                    )
        if pooled:
            for window in _WINDOWS:
                for field in ("minutes", "xp"):
                    change = total[f"pool_{window}_{field}"] - total[f"pool_baseline_{field}"]
                    total[f"pool_{window}_delta_{field}"] = change
                    total[f"{window}_pool_interaction_{field}"] = (
                        change - total[f"{window}_delta_{field}"]
                    )
        totals.append(total)
    totals.sort(key=lambda r: (-abs(r["early_delta_xp"]), r["code"]))
    return totals, per_leg


def _cell(x: Any) -> Any:
    if isinstance(x, float):
        return round(x, 6)
    if isinstance(x, str) and x.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + x
    return x


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    report = read_paired_report(args.report)
    totals, legs = summarize(report)
    if not totals:
        raise ValueError("no later fixtures")
    args.output_dir.mkdir(exist_ok=False)
    for name, rows in (("later-weeks", totals), ("fixtures", legs)):
        with (args.output_dir / (name + ".csv")).open("x", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            meta = ("season", "as_of", "injury_return", "run_id")
            writer.writerow([*rows[0], *meta])
            for r in rows:
                writer.writerow([*(_cell(r[k]) for k in rows[0]), *(report[k] for k in meta)])
    print(f"Conditional review only. {len(totals)} players with later legs, {len(legs)} fixtures.")


if __name__ == "__main__":
    main()
