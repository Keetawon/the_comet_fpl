"""Descriptive 2026-27 GW1-15 assist study. No forecasts, fitting or event attribution.

These records are player-fixture totals. Printed 0.00 is a rounded xA value.
A converted penalty or opponent own goal on the same side supplies context only.
"""

import gzip
import hashlib
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from scripts.v31_attack_history import _GW15, _POSITIONS, _records, _Registry
from scripts.v31_attack_history import _read as _history
from scripts.v31_attack_review import reconcile
from scripts.v31_recovery_history import _parse, _payloads

type Row = dict[str, Any]
_PENALTIES = "1e42baf359f73449d6fd6ed24aecd9e0773b19cc7230c7096282223214f0a0e3"


def _sides(history: Row, package: Row) -> dict[tuple[int, bool], Row]:
    if package["season"] != history["season"] or package["audit_version"] != "v3.1-penalties":
        raise ValueError("unexpected penalty audit")
    # Consume only the shared score, club, kickoff and converted penalty checks.
    games = package["fixtures"]
    checked = reconcile(history["sides"], games, 0.0, 0.0)
    result = {(s["fixture"], s["home"]): s for s in checked}
    for game in games:
        for side in game["sides"]:
            record = result[game["fixture"], side["side"] == "home"]
            attempts = side["corrected_attempts"]
            if attempts is None:
                attempts = side["baseline_attempts"]
            if (
                side["attempts_reconciled"] is not True
                or type(attempts) is not int
                or attempts < record["penalty_goals"]
            ):
                raise ValueError("missing or inconsistent penalty attempts")
            record["penalty_attempts"] = attempts
    return result


def _legs(folder: Path, history: Row, package: Row) -> list[Row]:
    sides = _sides(history, package)
    files, digest = _payloads(folder, (folder / "manifest.json").read_bytes())
    if digest != history["history_digest"]:
        raise ValueError("history digest changed during read")
    boot = _parse(gzip.decompress(files["bootstrap-static.json.gz"]))
    registry = _Registry.model_validate(boot, strict=True)
    players = {p.id: p for p in registry.elements}
    names = {p["code"]: p["web_name"] for p in boot["elements"]}
    clubs = {t["code"]: t["short_name"] for t in boot["teams"]}
    if any(not isinstance(v, str) or not v.strip() for v in (*names.values(), *clubs.values())):
        raise ValueError("missing player or club display name")
    rows = []
    for leg in _records(files["element-summary.tar.gz"], players):
        side = sides[leg.fixture, leg.was_home]
        opp = sides[leg.fixture, not leg.was_home]
        player = players[leg.element]
        xa = int(leg.expected_assists.replace(".", ""))
        rows.append(
            {
                "season": history["season"],
                "gw": leg.round,
                "fixture": leg.fixture,
                "kickoff_time": side["kickoff_time"],
                "code": player.code,
                "name": names[player.code],
                "position": _POSITIONS[player.element_type],
                "team_code": side["team_code"],
                "team": clubs[side["team_code"]],
                "opponent_code": opp["team_code"],
                "opponent": clubs[opp["team_code"]],
                "home": leg.was_home,
                "minutes": leg.minutes,
                "assists": leg.assists,
                "xa": xa / 100,
                "xa_hundredths": xa,
                "team_goals": side["team_goals"],
                "opponent_own_goals": side["opponent_own_goals"],
                "penalty_goals": side["penalty_goals"],
                "penalty_attempts": side["penalty_attempts"],
                "match_own_goals": side["opponent_own_goals"] + opp["opponent_own_goals"],
                "match_penalty_goals": side["penalty_goals"] + opp["penalty_goals"],
                "match_penalty_attempts": side["penalty_attempts"] + opp["penalty_attempts"],
            }
        )
    return sorted(rows, key=lambda r: (r["gw"], r["fixture"], r["code"]))


def _counts(rows: list[Row]) -> Row:
    """Count repeat players by distinct assisted fixtures. Double assists count twice."""
    assisted = [r for r in rows if r["assists"] > 0]
    appearances = Counter(r["code"] for r in assisted)
    totals: Counter[int] = Counter()
    for row in assisted:
        totals[row["code"]] += row["assists"]
    return {
        "player_rows": len(rows),
        "appearances": sum(r["minutes"] > 0 for r in rows),
        "le_005_appearances": sum(r["minutes"] > 0 and r["xa_hundredths"] <= 5 for r in rows),
        "minutes": sum(r["minutes"] for r in rows),
        "xa": sum(r["xa_hundredths"] for r in rows) / 100,
        "assists": totals.total(),
        "assist_rows": len(assisted),
        "assisting_players": len(totals),
        "repeat_players": sum(n >= 2 for n in appearances.values()),
        "repeat_assists": sum(totals[c] for c, n in appearances.items() if n >= 2),
        "top_player_assists": max(totals.values(), default=0),
        "top_three_assists": sum(n for _, n in totals.most_common(3)),
        "zero_xa_assists": sum(r["assists"] for r in assisted if r["xa_hundredths"] == 0),
        "le_005_assists": sum(r["assists"] for r in assisted if r["xa_hundredths"] <= 5),
        "le_010_assists": sum(r["assists"] for r in assisted if r["xa_hundredths"] <= 10),
        "with_og_assists": sum(r["assists"] for r in assisted if r["opponent_own_goals"]),
        "with_penalty_goal_assists": sum(r["assists"] for r in assisted if r["penalty_goals"]),
        "with_both_assists": sum(
            r["assists"] for r in assisted if r["opponent_own_goals"] and r["penalty_goals"]
        ),
        "neither_assists": sum(
            r["assists"] for r in assisted if not (r["opponent_own_goals"] or r["penalty_goals"])
        ),
        "no_og_or_attempt_assists": sum(
            r["assists"] for r in assisted if not (r["opponent_own_goals"] or r["penalty_attempts"])
        ),
        "match_neither_assists": sum(
            r["assists"] for r in assisted if not (r["match_own_goals"] or r["match_penalty_goals"])
        ),
        "match_no_og_or_attempt_assists": sum(
            r["assists"]
            for r in assisted
            if not (r["match_own_goals"] or r["match_penalty_attempts"])
        ),
    }


def _compare(rows: list[Row]) -> Row:
    return {
        **_counts([r for r in rows if r["position"] == "FWD"]),
        "league_appearances": sum(r["minutes"] > 0 for r in rows),
        "league_assists": sum(r["assists"] for r in rows),
        "league_xa": sum(r["xa_hundredths"] for r in rows) / 100,
        "league_minutes": sum(r["minutes"] for r in rows),
    }


def _tables(rows: list[Row]) -> Row:
    forwards = [r for r in rows if r["position"] == "FWD"]
    groups: dict[int, list[Row]] = defaultdict(list)
    for row in forwards:
        groups[row["code"]].append(row)
    players = []
    for code, group in groups.items():
        if not any(r["minutes"] or r["assists"] for r in group):
            continue
        counts = _counts(group)
        players.append(
            {
                "code": code,
                "name": group[0]["name"],
                "teams": ", ".join(
                    sorted({r["team"] for r in group if r["minutes"] or r["assists"]})
                ),
                **{
                    k: counts[k]
                    for k in (
                        "appearances",
                        "minutes",
                        "xa",
                        "assists",
                        "assist_rows",
                        "zero_xa_assists",
                        "le_005_assists",
                        "le_010_assists",
                        "neither_assists",
                    )
                },
            }
        )
    return {
        "summary": _compare(rows),
        "low_xa": _compare([r for r in rows if r["xa_hundredths"] <= 5]),
        "by_position": {
            pos: _counts([r for r in rows if r["position"] == pos]) for pos in _POSITIONS.values()
        },
        "by_period": [
            {
                "period": f"GW{first}-{first + 4}",
                **_compare([r for r in rows if first <= r["gw"] <= first + 4]),
            }
            for first in (1, 6, 11)
        ],
        "by_xa": [
            {
                "band": label,
                **_compare(
                    [
                        r
                        for r in rows
                        if lo <= r["xa_hundredths"] and (hi is None or r["xa_hundredths"] <= hi)
                    ]
                ),
            }
            for label, lo, hi in (
                ("0.00", 0, 0),
                ("0.01-0.05", 1, 5),
                ("0.06-0.10", 6, 10),
                (">0.10", 11, None),
            )
        ],
        "above_xa": [
            {
                "above": threshold / 100,
                **_compare([r for r in rows if r["xa_hundredths"] > threshold]),
            }
            for threshold in (0, 5, 10)
        ],
        "by_player": sorted(players, key=lambda r: (-r["assists"], r["code"])),
        "cases": [r for r in forwards if r["assists"]],
    }


def _read(folder: Path, penalties: Path, history_digest: str, penalty_digest: str) -> Row:
    history = _history(folder, history_digest)
    raw = penalties.read_bytes()
    if hashlib.sha256(raw).hexdigest() != penalty_digest:
        raise ValueError("unexpected penalty digest")
    package = _parse(raw)
    tables = _tables(_legs(folder, history, package))
    for pos, observed in history["by_position"].items():
        measured = tables["by_position"][pos]
        if any(
            measured[k] != observed[k] for k in ("assists", "player_rows", "appearances", "minutes")
        ) or (
            measured["xa"] != observed["xa_hundredths"] / 100
            or measured["zero_xa_assists"] != observed["assists_with_zero_xa"]
        ):
            raise ValueError("position totals differ from official history")
    return {
        "season": history["season"],
        "captured_at": history["captured_at"],
        "history_digest": history_digest,
        "penalty_sha256": penalty_digest,
        "penalty_as_of": package["as_of"],
        **tables,
    }


def report(folder: Path, penalties: Path) -> Row:
    """Use the GW15 registry for positions and historical team at kickoff for each row."""
    return _read(folder, penalties, _GW15, _PENALTIES)
