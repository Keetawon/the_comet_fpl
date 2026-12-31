"""GW1-15 descriptive lineup and provider assist evidence, isolated from predictions.

Lineups indicate a nominal starting row only. Provider corroboration is by
player, club and fixture. FPL-only credits carry no inferred play type.
"""

import gzip
import hashlib
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

import duckdb
from scripts.v31_attack_history import _POSITIONS, _records, _Registry, audit
from scripts.v31_recovery_history import _parse, _payloads

from fpl.publish.export import _utc_from_epoch_us
from fpl.publish.v31_player_history import _state
from fpl.transform.competitive_participation import _event_time, uint

type Row = dict[str, Any]

_CUTOFF = datetime.fromisoformat("2026-12-16T02:44:47.369070+00:00")
_SHA = "ea7bc072358726364729eba25c3b046cb5fc1852f1c479a7652a9d9ab403dc17"


def _official(folder: Path, history: Row) -> list[Row]:
    files, digest = _payloads(folder, (folder / "manifest.json").read_bytes())
    if digest != history["history_digest"]:
        raise ValueError("changed history digest")
    boot = _parse(gzip.decompress(files["bootstrap-static.json.gz"]))
    registry = _Registry.model_validate(boot, strict=True)
    players = {p.id: p for p in registry.elements}
    if any(p["opta_code"] != f"p{p['code']}" for p in boot["elements"]):
        raise ValueError("unmatched provider player identity")
    names = {p["code"]: p["web_name"] for p in boot["elements"]}
    teams = {t["id"]: t for t in boot["teams"]}
    labels = {t["code"]: t["short_name"] for t in teams.values()}
    games: dict[int, Row] = {}
    for g in _parse(gzip.decompress(files["fixtures.json.gz"])):
        if g["event"] is None or g["event"] > 15:
            continue
        games[g["id"]] = {
            "fixture": g["id"],
            "match_id": g["code"],
            "gw": g["event"],
            "kickoff": datetime.fromisoformat(g["kickoff_time"]),
            "home": teams[g["team_h"]]["code"],
            "away": teams[g["team_a"]]["code"],
            "home_score": g["team_h_score"],
            "away_score": g["team_a_score"],
            "players": {},
        }
    if len(games) != history["summary"]["fixtures"] or len(
        {g["match_id"] for g in games.values()}
    ) != len(games):
        raise ValueError("ambiguous fixture identity")
    for leg in _records(files["element-summary.tar.gz"], players):
        g = games[leg.fixture]
        player = players[leg.element]
        g["players"][player.code] = {
            "code": player.code,
            "name": names[player.code],
            "position": _POSITIONS[player.element_type],
            "team": labels[g["home" if leg.was_home else "away"]],
            "team_code": g["home" if leg.was_home else "away"],
            "opponent": teams[leg.opponent_team]["short_name"],
            "home": leg.was_home,
            "starts": leg.starts,
            "minutes": leg.minutes,
            "goals": leg.goals_scored,
            "own_goals": leg.own_goals,
            "assists": leg.assists,
            "xa_hundredths": int(leg.expected_assists.replace(".", "")),
        }
    return sorted(games.values(), key=lambda g: (g["gw"], g["fixture"]))


def _sources(c: duckdb.DuckDBPyConnection, games: list[Row]) -> dict[int, Row]:
    expected = {g["fixture"]: g["match_id"] for g in games}
    links = c.execute(
        """
        SELECT fixture,sdp_match_id FROM stg_pl_sdp_fixture_crosswalk
        WHERE season='2026-27' AND resolved_at<=? AND fixture IN (SELECT unnest(?))
          AND corroborated_teams AND corroborated_kickoff AND corroborated_score
    """,
        [_CUTOFF, list(expected)],
    ).fetchall()
    if len(links) != len(expected) or dict(links) != expected:
        raise ValueError("unverified fixture crosswalk")
    raw = c.execute(
        """
        SELECT sdp_match_id,endpoint,payload_id,epoch_us(fetched_at),sha256,payload::VARCHAR
        FROM raw_pl_sdp_payload
        WHERE season='2026-27' AND provider='pl_sdp' AND status_code=200 AND fetched_at<=?
          AND endpoint IN ('match_events','match_lineups') AND sdp_match_id IN (SELECT unnest(?))
        QUALIFY fetched_at=max(fetched_at) OVER (PARTITION BY sdp_match_id,endpoint)
    """,
        [_CUTOFF, list(expected.values())],
    ).fetchall()
    result: dict[int, Row] = defaultdict(dict)
    for match, endpoint, pid, fetched_us, sha, body in raw:
        if endpoint in result[match]:
            raise ValueError("ambiguous latest receipt")
        result[match][endpoint] = {
            "payload_id": pid,
            # A bare TIMESTAMPTZ needs pytz, which is not a project dependency.
            "fetched_at": _utc_from_epoch_us(fetched_us),
            "sha256": sha,
            "body": body,
        }
    return result


def _payload(game: Row, source: Row) -> Row:
    raw = source["body"].encode()
    if not game["kickoff"] <= source["fetched_at"] <= _CUTOFF:
        raise ValueError("receipt outside observation window")
    if hashlib.sha256(raw).hexdigest() != source["sha256"]:
        raise ValueError("payload digest mismatch")
    data: Row = _parse(raw)
    return data


def _roles(game: Row, source: Row) -> dict[int, str]:
    data = _payload(game, source)
    result: dict[int, str] = {}
    for side in ("home", "away"):
        team = data[side + "_team"]
        form = team["formation"]
        club = game[side]
        if uint(team["teamId"], "team") != club or uint(form["teamId"], "formation team") != club:
            raise ValueError("lineup club mismatch")
        lines = [[uint(n, "formation player") for n in line] for line in form["lineup"]]
        starters = [code for line in lines for code in line]
        tagged = [uint(p["id"], "player") for p in team["players"] if p["position"] != "Substitute"]
        official = {
            code for code, p in game["players"].items() if p["starts"] and p["team_code"] == club
        }
        if (
            len(lines) < 2
            or len(lines[0]) != 1
            or not all(lines)
            or "-".join(str(len(line)) for line in lines[1:]) != form["formation"]
            or len(starters) != 11
            or len(tagged) != 11
            or set(starters) != official
            or set(tagged) != official
        ):
            raise ValueError(f"inconsistent starting XI for club {club}")
        top = lines[-1]
        label = {1: "single", 2: "pair", 3: "three"}.get(len(top), "other_front")
        for code in starters:
            result[code] = label if code in top else "behind"
    return result


def _assists(game: Row, source: Row) -> dict[int, list[str]]:
    data = _payload(game, source)
    players = game["players"]
    observed: dict[int, list[str]] = defaultdict(list)
    goals: Counter[int] = Counter()
    own: Counter[int] = Counter()
    for side in ("home", "away"):
        team = data[side + "Team"]
        club = game[side]
        if uint(team["id"], "event club") != club or len(team["goals"]) != game[side + "_score"]:
            raise ValueError("event team or score mismatch")
        for event in team["goals"]:
            stamp, _ = _event_time(event)
            if not game["kickoff"] <= stamp <= source["fetched_at"]:
                raise ValueError("goal time outside observation window")
            code = uint(event["playerId"], "scorer")
            kind = event["goalType"]
            if kind == "Own" and players[code]["team_code"] != club:
                own[code] += 1
            elif kind in ("Goal", "Penalty") and players[code]["team_code"] == club:
                goals[code] += 1
            else:
                raise ValueError("scorer identity mismatch")
            if event["assistPlayerId"] is not None:
                assister = uint(event["assistPlayerId"], "assister")
                if assister == code or players[assister]["team_code"] != club:
                    raise ValueError("assister identity mismatch")
                observed[assister].append(str(event["time"]))
    if any(goals[k] != p["goals"] or own[k] != p["own_goals"] for k, p in players.items()):
        raise ValueError("scorer credits differ")
    if any(len(times) > players[k]["assists"] for k, times in observed.items()):
        raise ValueError("assister credits differ")
    return observed


def _counts(rows: list[Row]) -> Row:
    matched = [r for r in rows if r["shared"] is not None]
    low = [r for r in matched if r["xa_hundredths"] <= 5]
    return {
        "appearances": len(rows),
        "starts": sum(r["starts"] for r in rows),
        "assists": sum(r["assists"] for r in rows),
        "event_appearances": len(matched),
        "event_assists": sum(r["assists"] for r in matched),
        "shared": sum(r["shared"] for r in matched),
        "fpl_only": sum(r["fpl_only"] for r in matched),
        "low_xa_assists": sum(r["assists"] for r in low),
        "low_xa_shared": sum(r["shared"] for r in low),
        "low_xa_fpl_only": sum(r["fpl_only"] for r in low),
    }


def _analyze(games: list[Row], sources: dict[int, Row]) -> Row:
    rows = []
    coverage = []
    for game in games:
        info = {k: v for k, v in game.items() if k not in ("players", "kickoff")}
        info["home_code"] = info.pop("home")
        info["away_code"] = info.pop("away")
        info["kickoff_time"] = game["kickoff"].isoformat()
        status = dict(info)
        evidence: dict[str, Any] = {}
        for label, check in (("events", _assists), ("lineups", _roles)):
            source = sources.get(game["match_id"], {}).get("match_" + label)
            status[label] = "missing"
            if source is None:
                continue
            status[label + "_known_at"] = source["fetched_at"].isoformat()
            status[label + "_payload_id"] = source["payload_id"]
            status[label + "_sha256"] = source["sha256"]
            try:
                evidence[label] = check(game, source)
                status[label] = "verified"
            except (ValueError, KeyError, TypeError) as exc:
                status[label] = "conflict"
                status[label + "_reason"] = str(exc)
        coverage.append(status)
        for code, player in sorted(game["players"].items()):
            if not player["minutes"]:
                if player["assists"]:
                    raise ValueError("assist on a zero-minute record")
                continue
            role = evidence["lineups"].get(code, "sub") if "lineups" in evidence else None
            times = evidence["events"].get(code, []) if "events" in evidence else None
            shared = len(times) if times is not None else None
            rows.append(
                {
                    **info,
                    **player,
                    "role": role,
                    "xa": player["xa_hundredths"] / 100,
                    "events": status["events"],
                    "lineups": status["lineups"],
                    "event_times": times,
                    "shared": shared,
                    "fpl_only": player["assists"] - shared if shared is not None else None,
                }
            )
    observed = [r for r in rows if r["shared"] is not None]
    forwards = [r for r in rows if r["position"] == "FWD"]
    return {
        "coverage": coverage,
        "summary": _counts(observed),
        "by_position": {
            pos: _counts([r for r in observed if r["position"] == pos])
            for pos in _POSITIONS.values()
        },
        "by_role": {
            label: _counts([r for r in forwards if r["role"] == label])
            for label in sorted({r["role"] for r in forwards if r["role"] is not None})
        },
        "all_forwards": _counts(forwards),
        "cases": [r for r in forwards if r["assists"]],
    }


def report(folder: Path, database: Path) -> Row:
    """Only the retained December 16 copy, plus the checked GW15 outcome archive."""
    database = database.resolve(strict=True)
    if database.name != "forecast-source.duckdb":
        raise ValueError("require a retained forecast-source.duckdb copy")
    history = audit(folder)
    games = _official(folder, history)
    state = _state(database)
    with database.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != _SHA or state != _state(database):
            raise ValueError("retained copy digest mismatch")
    with duckdb.connect(
        str(database),
        read_only=True,
        config={"enable_external_access": "false", "threads": 2, "memory_limit": "1200MB"},
    ) as c:
        c.execute("SET TimeZone='UTC'")
        sources = _sources(c, games)
    if _state(database) != state:
        raise ValueError("changed retained copy")
    return {
        "season": history["season"],
        "known_by": _CUTOFF.isoformat(),
        "database_sha256": _SHA,
        "outcomes_captured_at": history["captured_at"],
        "history_digest": history["history_digest"],
        **_analyze(games, sources),
    }
