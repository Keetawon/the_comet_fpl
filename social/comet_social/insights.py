"""Deterministic editorial ranking of complete observed facts. No model fitting."""

from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache
from itertools import takewhile
from pathlib import Path
from typing import cast

from .sources import Json, _digest


@lru_cache
def _rules() -> Json:
    """Read the repository's season rules when mounted. Never recreate thresholds."""
    try:
        import yaml

        path = Path(__file__).resolve().parents[2] / "config/scoring_2026_27.yaml"
        return cast(Json, yaml.safe_load(path.read_text("utf-8")))
    except (ImportError, FileNotFoundError):
        return {}


def _tail(rows: list[Json], test: Callable[[Json], bool]) -> list[Json]:
    return list(reversed(list(takewhile(test, reversed(rows)))))


def fpl_blank(row: Json, position: str, rules: Json) -> bool | None:
    """No goals, assists, bonus, or positional clean sheet, DC or save return.

    Unknown contributions stay unknown. Appearance points and deductions are
    separate. DNPs are excluded before checking appearance streaks.
    """
    if not rules or not row.get("minutes") or row.get("provisional"):
        return None
    fields = ["goals_scored", "assists", "bonus"]
    if rules["clean_sheets"]["points"].get(position):
        fields.append("clean_sheets")
    if any(row.get(k) is None for k in fields):
        return None
    if any(row[k] for k in fields):
        return False
    threshold = rules["defensive_contribution"]["thresholds"].get(position)
    if threshold is not None:
        if row.get("defensive_contribution") is None:
            return None
        if row["defensive_contribution"] >= threshold:
            return False
    if position == "GK":
        # Player logs currently omit penalties_saved.
        if row.get("penalties_saved") is None or row.get("saves") is None:
            return None
        if row["penalties_saved"] or row["saves"] >= rules["saves"]["unit"]:
            return False
    return True


def detect(match: Json) -> list[Json]:
    """Return ordered validated insights. Actuals are sorted oldest first."""
    found = []
    rules = _rules()
    if rules.get("season") != match["season"]:
        rules = {}

    def inspect_team(side: str) -> None:
        team = match[side]
        name = team["name"]
        rows = team.get("history", [])

        def add(
            category: str,
            text: str,
            sample: list[Json],
            evidence: Json,
            method: str,
            weight: int,
            player: Json | None = None,
            *,
            source: str | None = None,
        ) -> None:
            if not sample or any(r.get("provisional") for r in sample):
                return
            subject = player["name"] if player else name
            unit = "appearances" if player else "team_matches"
            src = source or ("player_actuals" if player else "team_actuals")
            # Explicit, bounded editorial proxies. No claim of a p-value or expected engagement.
            scores = {
                "sample_support": min(20, len(sample) * 3),
                "rarity": min(25, weight),
                "fpl_relevance": 15 if player else 12,
                "popularity": min(10, int(player.get("ownership") or 0)) if player else 0,
                "recency": 10
                if rows and sample[-1].get("fixture") == rows[-1].get("fixture")
                else 6,
                "narrative": min(weight, 10),
                "discussion": 10
                if category
                in {"clean_sheet_drought", "attacking_blanks", "repeated_points", "under_xg"}
                else 5,
            }
            entry = {
                "category": category,
                "subject": subject,
                "team_code": team["team_code"],
                "player_code": player["code"] if player else None,
                "sample_size": len(sample),
                "unit": unit,
                "period": [sample[0]["kickoff_time"], sample[-1]["kickoff_time"]],
                "fixture_ids": [x["fixture"] for x in sample],
                "source": src,
                "timestamp": match["updated_at"],
                "method": method,
                "evidence": evidence,
                "text": text,
                "relevance": sum(scores.values()),
                "score_components": scores,
                "validation": "verified_descriptive",
            }
            entry["id"] = (
                category
                + "-"
                + _digest(
                    [
                        match["season"],
                        match["fixture"],
                        team["team_code"],
                        entry["player_code"],
                        entry["fixture_ids"],
                        evidence,
                    ]
                )[:14]
            )
            found.append(entry)

        dry = _tail(rows, lambda r: r["goals_against"] > 0)
        if len(dry) >= 5:
            add(
                "clean_sheet_drought",
                f"{name} เสียประตูมา {len(dry)} นัดติดในลีก",
                dry,
                {"conceded": [r["goals_against"] for r in dry]},
                "trailing league games conceding",
                len(dry) * 2,
            )
        form = team["form"]
        if form["played"] == 5:
            if form["cs"] >= 3:
                add(
                    "clean_sheets",
                    f"{name} เก็บคลีนชีตได้ {form['cs']} จาก 5 นัดหลังในลีก",
                    rows[-5:],
                    {"clean_sheets": form["cs"]},
                    "clean sheets in last five games",
                    form["cs"] * 4,
                )
            if form["xg_n"] == 5 and form["xg"] - form["gf"] >= 3:
                add(
                    "under_xg",
                    f"5 นัดหลังในลีก {name} ยิงได้ {form['gf']} ประตู จาก xG รวม {form['xg']:.2f}",
                    rows[-5:],
                    {"goals": form["gf"], "xg": form["xg"]},
                    "five complete FPL xG reports vs goals",
                    18,
                )
            add(
                "recent_goals",
                f"5 นัดหลังในลีก {name} ยิง {form['gf']} เสีย {form['ga']} ประตู",
                rows[-5:],
                {"gf": form["gf"], "ga": form["ga"]},
                "sum last five league goals",
                5,
            )
        for p in team["players"]:
            apps = [a for a in p["appearances"] if a.get("minutes") and a["minutes"] > 0]
            if not apps:
                continue
            who = p["name"]
            if p["position"] in {"MID", "FWD"}:
                blanks = _tail(apps, lambda r: r.get("goals_scored") == 0 and r.get("assists") == 0)
                if len(blanks) >= 4 and min(r["minutes"] for r in blanks) >= 30:
                    add(
                        "attacking_blanks",
                        f"{who} ไม่ยิงไม่จ่ายมา {len(blanks)} นัดที่ลงเล่นติดต่อกันในลีก",
                        blanks,
                        {"goals": 0, "assists": 0},
                        "consecutive goalless, assistless appearances",
                        len(blanks) * 3,
                        p,
                    )
                    if len(blanks) >= 5 and all(
                        r.get("expected_goals") is not None for r in blanks[-5:]
                    ):
                        xg = sum(r["expected_goals"] for r in blanks[-5:])
                        if xg >= 2:
                            add(
                                "player_xg",
                                f"{who} มี xG รวม {xg:.2f} จาก 5 นัดหลังที่ลงเล่น แต่ยังยิงไม่ได้",
                                blanks[-5:],
                                {"xg": xg, "goals": 0},
                                "xG total in five consecutive goalless appearances",
                                21,
                                p,
                            )
            if side == "home":
                streak = _tail(
                    [r for r in apps if r["was_home"]], lambda r: (r.get("goals_scored") or 0) > 0
                )
                if len(streak) >= 3:
                    add(
                        "home_scoring",
                        f"{who} ยิงได้ทุกนัดที่ลงเล่นในบ้าน {len(streak)} เกมหลังสุดในลีก",
                        streak,
                        {"goals": [r["goals_scored"] for r in streak]},
                        "consecutive home scoring appearances",
                        len(streak) * 5,
                        p,
                    )
            last_points = apps[-1].get("points_under_rules_2026_27")
            if last_points is not None:

                def same_points(row: Json, points: int = last_points) -> bool:
                    return bool(row.get("points_under_rules_2026_27") == points)

                same = _tail(apps, same_points)
                if len(same) >= 4:
                    add(
                        "repeated_points",
                        f"{who} ได้ {last_points} แต้ม FPL เท่ากันเป๊ะ {len(same)} นัดติดที่ลงเล่น",
                        same,
                        {"points": last_points},
                        "identical points under 2026/27 replay rules",
                        len(same) * 5,
                        p,
                    )

            def blank(row: Json, position: str = p["position"]) -> bool:
                return fpl_blank(row, position, rules) is True

            blanks = _tail(apps, blank)
            if len(blanks) >= 5:
                add(
                    "fpl_blanks",
                    f"{who} ได้แค่แต้มลงสนามก่อนหักคะแนนมา {len(blanks)} นัดติดที่ลงเล่น",
                    blanks,
                    {"returns": 0, "position": p["position"]},
                    "no scoring returns under position rules",
                    17,
                    p,
                )
            last = apps[-5:]
            if len(last) != 5:
                continue
            threshold = (
                rules.get("defensive_contribution", {}).get("thresholds", {}).get(p["position"])
            )
            if threshold and all(r.get("defensive_contribution") is not None for r in last):
                earned = sum(r["defensive_contribution"] >= threshold for r in last)
                if earned >= 4:
                    add(
                        "defensive_contribution",
                        f"{who} ถึงเกณฑ์แต้มเกมรับ {earned} จาก 5 นัดหลังที่ลงเล่น",
                        last,
                        {"threshold": threshold, "hits": earned},
                        "position-specific defensive contribution hits",
                        17,
                        p,
                    )
            if p["position"] == "GK" and all(r.get("saves") is not None for r in last):
                saves = sum(r["saves"] for r in last)
                if saves >= 20:
                    add(
                        "saves",
                        f"{who} เซฟไป {saves} ครั้งใน 5 นัดหลังที่ลงเล่น",
                        last,
                        {"saves": saves},
                        "total saves across latest five appearances",
                        16,
                        p,
                    )
            if all(r.get("points_under_rules_2026_27") is not None for r in last):
                points = sum(r["points_under_rules_2026_27"] for r in last)
                if points >= 30:
                    add(
                        "recent_points",
                        f"{who} เก็บไป {points} แต้ม FPL จาก 5 นัดหลังที่ลงเล่น",
                        last,
                        {"points": points},
                        "five appearance sum under 2026/27 replay rules",
                        min(20, points - 23),
                        p,
                    )

    for side in ("home", "away"):
        inspect_team(side)
    found.sort(key=lambda x: (-x["relevance"], x["id"]))
    # Lead with different subjects, retaining all validated alternatives for the editor.
    ordered = []
    seen = set()
    for item in found:
        key = (item["team_code"], item["player_code"])
        if key not in seen:
            seen.add(key)
            ordered.append(item)
    return ordered + [item for item in found if item not in ordered]
