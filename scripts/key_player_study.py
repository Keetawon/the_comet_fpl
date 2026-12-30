"""Key-player absence study: fit on development seasons, score held-out once, list players.

    python scripts/key_player_study.py develop  --db fpl.duckdb
    python scripts/key_player_study.py evaluate --db fpl.duckdb   # once, clean worktree
    python scripts/key_player_study.py report   --db fpl.duckdb --out key_players.json
    python scripts/key_player_study.py notice   --db fpl.duckdb   # dashboard notice, descriptive

The database is ``fpl.jobs.build_db`` plus the finalized 2026-27 player-history package and
a daily capture loaded with ``fpl.jobs.load_snapshots``. It is opened read-only. The replay is
event-time retrospective: match facts precede each gameweek's first kickoff, but provider
corrections published later are not undone. Offline research; no forecast reads its output.
"""

from __future__ import annotations

import argparse
import gzip
import json
import math
import random
import subprocess
import sys
from bisect import bisect_left
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb

from fpl.jobs.prospective_points_v1 import availability_multiplier
from fpl.models.football_engine_v3 import (
    MAX_GOALS,
    FootballEngineV3,
    HistoricalMatchSide,
    MatchPredictionV3,
    V3Hyperparameters,
    dixon_coles_nb_grid,
    negbin_pmf,
)
from fpl.models.key_players import (
    AbsenceCoefficients,
    SquadMember,
    absence_effect,
    credit_shares,
)
from fpl.models.player_engine_v3 import _price_ast_prior_90, _price_npg_prior_90

REPO = Path(__file__).resolve().parents[1]
CONFIG = REPO / "config" / "key_player_absence_v1.json"
RESULT = REPO / "results" / "key_player_absence_v1.json"
SEASONS = ("2021-22", "2022-23", "2023-24", "2024-25", "2025-26", "2026-27")
SEASON_INDEX = {s: i for i, s in enumerate(SEASONS)}
DAY = 86_400.0
LN2 = math.log(2.0)
ENGINE = V3Hyperparameters()
# Player rates: V3's long half-life and summer retention, shrunk to its launch-price priors.
RATE_HALF_LIFE, RATE_PRIOR_90S, RATE_SUMMER = 180.0, 6.0, 0.76
MIN_PRIOR_MATCHES = 4  # both clubs, current season
Row = dict[str, Any]

_LIVE = """
WITH team AS (SELECT DISTINCT season, team_id, team_code FROM stg_live_team_version
              WHERE known_at <= $as_of),
fx AS (SELECT * FROM (SELECT *, row_number() OVER (PARTITION BY season, fixture
              ORDER BY known_at DESC) rn FROM stg_live_fixture_version
              WHERE known_at <= $as_of) WHERE rn = 1)
"""
_PLAYER = """p.season, p.gw, p.fixture, epoch(p.kickoff_time) ko, p.code, p.position pos,
    t.team_code team, p.minutes, p.starts, p.expected_goals xg, p.expected_assists xa, p.value"""


def _rows(con: duckdb.DuckDBPyConnection, sql: str, params: Row | None = None) -> list[Row]:
    result: list[Row] = con.execute(sql, params or {}).pl().to_dicts()
    return result


class League:
    """Match and player facts with ``kickoff < as_of``, indexed for point-in-time replay."""

    def __init__(self, con: duckdb.DuckDBPyConnection, as_of: datetime) -> None:
        bind = {"as_of": as_of}
        players = _rows(
            con,
            f"""{_LIVE} SELECT * FROM (
            SELECT {_PLAYER} FROM mart_fact_player_fixture p JOIN mart_dim_team t
              USING (season, team_id)
            UNION ALL SELECT {_PLAYER} FROM mart_fact_player_fixture_live p
              JOIN team t USING (season, team_id) JOIN fx USING (season, fixture)
              WHERE fx.finished AND p.known_at <= $as_of) WHERE ko < epoch($as_of)
            ORDER BY ko, fixture, code""",
            bind,
        )
        self.matches = _rows(
            con,
            f"""{_LIVE} SELECT * FROM (
            SELECT m.season, m.gw, m.fixture, epoch(m.kickoff_time) ko, t.team_code team,
              o.team_code opp, m.was_home home, m.goals_for gf, m.goals_against ga
              FROM mart_fact_team_match m JOIN mart_dim_team t USING (season, team_id)
              JOIN mart_dim_team o ON o.season = m.season AND o.team_id = m.opponent_team_id
            UNION ALL SELECT f.season, f.gw, f.fixture, epoch(f.kickoff_time), t.team_code,
              o.team_code, v.home, if(v.home, team_h_score, team_a_score),
              if(v.home, team_a_score, team_h_score)
              FROM fx f CROSS JOIN (VALUES (true), (false)) v(home)
              JOIN team t ON t.season = f.season AND t.team_id = if(v.home, team_h, team_a)
              JOIN team o ON o.season = f.season AND o.team_id = if(v.home, team_a, team_h)
              WHERE f.finished) WHERE ko < epoch($as_of) ORDER BY ko, fixture, home""",
            bind,
        )
        self.lineups: dict[tuple[str, int, int], dict[int, Row]] = defaultdict(dict)
        self.by_code: dict[int, list[Row]] = defaultdict(list)
        for r in players:
            # The archive records starts as 0 for everyone before 2022-23 GW16: unmeasured.
            if r["starts"] is None or (r["season"] == "2022-23" and r["gw"] <= 15):
                r["starts"] = int(r["minutes"] >= 60)
            sheet = self.lineups[(r["season"], r["fixture"], r["team"])]
            if r["code"] in sheet:
                raise ValueError(f"duplicate player-fixture row {r}")
            sheet[r["code"]] = r
            self.by_code[r["code"]].append(r)
        clubs = {s: {m["team"] for m in self.matches if m["season"] == s} for s in SEASONS}
        self.promoted = {
            s: frozenset(clubs[s] - clubs[SEASONS[i - 1]]) if i else frozenset()
            for i, s in enumerate(SEASONS)
        }
        self.by_team: dict[int, list[Row]] = defaultdict(list)
        for m in self.matches:
            side = self.lineups.get((m["season"], m["fixture"], m["team"]))
            if side is None:
                raise ValueError(f"match without player rows: {m}")
            xgs = [r["xg"] for r in side.values()]
            m["xg"] = None if any(x is None for x in xgs) else math.fsum(xgs)
            self.by_team[m["team"]].append(m)

    def engine(self, season: str, cutoff: float) -> FootballEngineV3:
        """V3's own fit on archive inputs (no SDP box touches, shots, penalties or cards)."""
        sides = [
            HistoricalMatchSide(
                season=m["season"],
                season_idx=SEASON_INDEX[m["season"]],
                gw=m["gw"],
                fixture=m["fixture"],
                kickoff_ts=m["ko"],
                team_code=m["team"],
                opponent_code=m["opp"],
                was_home=m["home"],
                goals=m["gf"],
                goals_against=m["ga"],
                team_xg=m["xg"],
                pen_goals=0,
                pen_attempts=0,
                opp_pen_attempts=0,
                red_cards=0,
                opp_red_cards=0,
                box_touches=21,
                sot=4,
                rest_hours=None,
                opp_rest_hours=None,
                missing_att=0.0,
                missing_def=0.0,
                opp_missing_att=0.0,
                opp_missing_def=0.0,
                is_promoted=m["team"] in self.promoted[m["season"]],
                opp_is_promoted=m["opp"] in self.promoted[m["season"]],
            )
            for m in self.matches
            if m["ko"] < cutoff
        ]
        engine = FootballEngineV3(ENGINE)
        engine.fit(
            sides,
            target_season_idx=SEASON_INDEX[season],
            cutoff_ts=cutoff,
            promoted_codes_in_target=self.promoted[season],
        )
        return engine

    def predict(
        self, engine: FootballEngineV3, season: str, gw: int, fixture: int, home: int, away: int
    ) -> MatchPredictionV3:
        return engine.predict_fixture(
            season=season,
            gw=gw,
            fixture=fixture,
            home_code=home,
            away_code=away,
            home_promoted=home in self.promoted[season],
            away_promoted=away in self.promoted[season],
        )

    def xgi_rate(self, code: int, pos: str, value: int, season: str, cutoff: float) -> float:
        weight = involvement = 0.0
        for r in self.by_code.get(code, []):
            if r["ko"] >= cutoff:
                break
            if r["minutes"] and r["xg"] is not None:
                w = math.exp(-LN2 * (cutoff - r["ko"]) / DAY / RATE_HALF_LIFE) * RATE_SUMMER ** (
                    SEASON_INDEX[season] - SEASON_INDEX[r["season"]]
                )
                weight += w * r["minutes"] / 90.0
                involvement += w * (r["xg"] + r["xa"])
        prior = _price_npg_prior_90(pos, value) + _price_ast_prior_90(pos, value)
        return float((involvement + RATE_PRIOR_90S * prior) / (weight + RATE_PRIOR_90S))

    def club_state(self, team: int, season: str, cutoff: float, roster: dict[int, Row]) -> Row:
        """The club as its rating saw it, plus V3's recent-minutes share per player."""
        history = self.by_team[team]
        history = history[: bisect_left(history, cutoff, key=lambda m: float(m["ko"]))]
        started: dict[int, float] = defaultdict(float)
        total = 0.0
        recent: dict[int, list[int]] = defaultdict(list)
        latest: dict[int, Row] = {}
        for m in history:
            w = math.exp(-LN2 * (cutoff - m["ko"]) / DAY / ENGINE.half_life_days) * (
                ENGINE.summer_retention ** (SEASON_INDEX[season] - SEASON_INDEX[m["season"]])
            )
            if w < 1e-4 and m["season"] != season:
                continue
            total += w
            for code, r in self.lineups[(m["season"], m["fixture"], team)].items():
                latest[code] = r
                started[code] += w * r["starts"]
                if m["season"] == season:
                    recent[code].append(r["minutes"])
        meta = latest | roster
        squad = [
            SquadMember(
                code=code,
                position=meta[code]["pos"],
                start_share=min(1.0, started.get(code, 0.0) / total) if total else 0.0,
                xgi_per_90=self.xgi_rate(
                    code, meta[code]["pos"], meta[code]["value"], season, cutoff
                ),
            )
            for code in sorted(meta)
        ]
        minutes = {c: math.fsum(v[-10:]) / (90.0 * len(v[-10:])) for c, v in recent.items()}
        return {
            "squad": squad,
            # Exactly V3's rule: at least three rows this season and 45% of recent minutes.
            "regulars": {c: s for c, s in minutes.items() if len(recent[c]) >= 3 and s >= 0.45},
        }


def absence_features(state: Row, missing: set[int]) -> dict[str, float]:
    """The same absentees valued two ways: V3's headcount rule and the player's credit."""
    position = {p.code: p.position for p in state["squad"]}
    v3_attack = v3_defence = 0.0
    for code in sorted(missing):
        share = state["regulars"][code]
        if position[code] in ("MID", "FWD"):
            v3_attack += 0.22 * share
        else:
            v3_defence += 0.25 * share
    effect = absence_effect(state["squad"], missing, AbsenceCoefficients(attack=1.0, defence=1.0))
    return {
        "v3_attack": min(0.65, v3_attack),
        "v3_defence": min(0.65, v3_defence),
        "log_remaining": math.log(effect.own_rate),
        "defenders_lost": math.log(effect.opponent_rate),
    }


def replay(
    league: League, seasons: Sequence[str], flags: dict[int, set[int]] | None = None
) -> list[Row]:
    """One row per team and match with measured xG and enough earlier matches.

    Absence is a regular's zero minutes, or a pre-deadline ``flags`` entry (GW -> codes).
    """
    sides: list[Row] = []
    for season, gw in sorted({(m["season"], m["gw"]) for m in league.matches}):
        if season not in seasons or (flags is not None and gw not in flags):
            continue
        games = [m for m in league.matches if m["season"] == season and m["gw"] == gw]
        cutoff = min(m["ko"] for m in games)
        engine = league.engine(season, cutoff)
        for m in games:
            if not m["home"] or m["xg"] is None:
                continue
            played = [
                sum(x["season"] == season and x["ko"] < cutoff for x in league.by_team[t])
                for t in (m["team"], m["opp"])
            ]
            if min(played) < MIN_PRIOR_MATCHES:
                continue
            fixture = m["fixture"]
            mp = league.predict(engine, season, gw, fixture, m["team"], m["opp"])
            pair = []
            for team, rate in ((m["team"], mp.lambda_home), (m["opp"], mp.lambda_away)):
                actual = next(
                    x
                    for x in league.by_team[team]
                    if (x["season"], x["fixture"]) == (season, fixture)
                )
                roster = league.lineups[(season, fixture, team)]
                state = league.club_state(team, season, cutoff, roster)
                missing = {
                    c
                    for c in state["regulars"]
                    if c in roster
                    and (roster[c]["minutes"] == 0 if flags is None else c in flags[gw])
                }
                row: Row = {
                    "season": season,
                    "gw": gw,
                    "fixture": fixture,
                    "team": team,
                    "rate": rate,
                    "goals": actual["gf"],
                    "xg": actual["xg"],
                    **absence_features(state, missing),
                }
                usual = math.fsum(p.start_share * p.xgi_per_90 for p in state["squad"])
                named = math.fsum(
                    p.xgi_per_90
                    for p in state["squad"]
                    if p.code in roster and roster[p.code]["starts"]
                )
                row["log_xi"] = math.log(named / usual)
                leaders = sorted(
                    (p for p in state["squad"] if p.code in state["regulars"] and p.code in roster),
                    key=lambda p: (-p.xgi_per_90, p.code),
                )
                row["leader_missing"] = float(bool(leaders) and leaders[0].code in missing)
                pair.append(row)
            for own, other in (pair, pair[::-1]):
                own["opp_v3_defence"] = other["v3_defence"]
                own["opp_defenders_lost"] = other["defenders_lost"]
            sides.extend(pair)
    return sides


def solve(a: list[list[float]], b: list[float]) -> list[float]:
    """Gaussian elimination with pivoting for the tiny normal equations below."""
    n = len(b)
    m = [[*row, v] for row, v in zip(a, b, strict=True)]
    for i in range(n):
        pivot = max(range(i, n), key=lambda r: abs(m[r][i]))
        m[i], m[pivot] = m[pivot], m[i]
        for r in range(n):
            if r != i:
                f = m[r][i] / m[i][i]
                m[r] = [x - f * y for x, y in zip(m[r], m[i], strict=True)]
    return [m[i][n] / m[i][i] for i in range(n)]


def fit(rows: Sequence[Row], terms: Sequence[str], target: str) -> dict[str, dict[str, float]]:
    """Quasi-Poisson log-linear correction to the V3 rate, errors clustered by fixture."""
    x = [[1.0, *(float(r[t]) for t in terms)] for r in rows]
    y = [float(r[target]) for r in rows]
    k = len(terms) + 1
    beta = [0.0] * k
    for _ in range(100):
        mu = [
            r["rate"] * math.exp(math.fsum(b * v for b, v in zip(beta, xi, strict=True)))
            for r, xi in zip(rows, x, strict=True)
        ]
        grad = [
            math.fsum((yi - m) * xi[j] for yi, m, xi in zip(y, mu, x, strict=True))
            for j in range(k)
        ]
        info = [
            [math.fsum(m * xi[i] * xi[j] for m, xi in zip(mu, x, strict=True)) for j in range(k)]
            for i in range(k)
        ]
        step = solve(info, grad)
        beta = [b + s for b, s in zip(beta, step, strict=True)]
        if max(map(abs, step)) < 1e-11:
            break
    else:
        raise ArithmeticError("correction fit did not converge")
    scores: dict[tuple[str, int], list[float]] = defaultdict(lambda: [0.0] * k)
    for r, yi, m, xi in zip(rows, y, mu, x, strict=True):
        s = scores[(r["season"], r["fixture"])]
        for j in range(k):
            s[j] += (yi - m) * xi[j]
    inverse = [solve(info, [float(i == j) for i in range(k)]) for j in range(k)]
    out = {}
    for j, name in enumerate(["intercept", *terms]):
        se = math.sqrt(
            math.fsum(
                math.fsum(inverse[j][i] * s[i] for i in range(k)) ** 2 for s in scores.values()
            )
        )
        out[name] = {"estimate": beta[j], "se": se, "t": beta[j] / se}
    return out


ARMS: dict[str, tuple[str, ...]] = {
    "null": (),
    "v3_rule": ("v3_attack", "opp_v3_defence"),
    "key_player": ("log_remaining", "opp_defenders_lost"),
    "xi_value": ("log_xi",),
}
V3_FIXED = {"v3_attack": -ENGINE.missing_att_coef, "opp_v3_defence": ENGINE.missing_def_coef}


def develop(sides: Sequence[Row]) -> Row:
    """Freeze every arm on development seasons. V3 keeps its production coefficients."""
    arms: Row = {}
    for arm, terms in ARMS.items():
        if arm == "v3_rule":
            shifted = [
                r | {"rate": r["rate"] * math.exp(math.fsum(V3_FIXED[t] * r[t] for t in terms))}
                for r in sides
            ]
            level = fit(shifted, (), "xg")["intercept"]["estimate"]
            arms[arm] = {"intercept": level, **V3_FIXED}
        else:
            arms[arm] = {k: v["estimate"] for k, v in fit(sides, terms, "xg").items()}
    return arms


def arm_rates(sides: Sequence[Row], arm: dict[str, float]) -> list[float]:
    return [
        r["rate"]
        * math.exp(
            arm["intercept"] + math.fsum(v * r[t] for t, v in arm.items() if t != "intercept")
        )
        for r in sides
    ]


def loss(target: str, y: float, rate: float) -> float:
    if target == "xg":  # Poisson deviance: proper for a mean, defined for continuous xG
        return 2.0 * ((y * math.log(y / rate) if y > 0 else 0.0) - (y - rate))
    return -math.log(max(1e-12, negbin_pmf(rate, ENGINE.nb_dispersion_r)[min(int(y), MAX_GOALS)]))


def compare(
    sides: Sequence[Row], arms: Row, better: str, worse: str, target: str, draws: int
) -> Row:
    """Mean paired loss reduction of ``better`` over ``worse`` with a fixture bootstrap."""
    a, b = arm_rates(sides, arms[better]), arm_rates(sides, arms[worse])
    clusters: dict[tuple[str, int], float] = defaultdict(float)
    total = 0.0
    for r, ra, rb in zip(sides, a, b, strict=True):
        base = loss(target, r[target], rb)
        total += base
        clusters[(r["season"], r["fixture"])] += base - loss(target, r[target], ra)
    values = list(clusters.values())
    rng = random.Random(20261230)
    n = len(values)
    means = sorted(math.fsum(rng.choices(values, k=n)) / len(sides) for _ in range(draws))
    gain = math.fsum(values) / len(sides)
    return {
        "mean_gain": gain,
        "relative_gain_pct": 100.0 * gain / (total / len(sides)),
        "ci95": [means[int(0.025 * draws)], means[int(0.975 * draws) - 1]],
        "sides": len(sides),
        "fixtures": n,
    }


COMPARISONS = (
    ("xi_value", "null"),
    ("key_player", "null"),
    ("v3_rule", "null"),
    ("key_player", "v3_rule"),
)


def score(sides: Sequence[Row], arms: Row, draws: int) -> Row:
    return {
        f"{a}_vs_{b}": {t: compare(sides, arms, a, b, t, draws) for t in ("xg", "goals")}
        for a, b in COMPARISONS
    } | {
        "leader_missing": {
            "cases": int(sum(r["leader_missing"] for r in sides)),
            **{t: fit(sides, ("leader_missing",), t)["leader_missing"] for t in ("xg", "goals")},
        },
        "slopes": {a: fit(sides, ARMS[a], "xg") for a in ("v3_rule", "key_player", "xi_value")},
    }


def _captures(root: Path) -> dict[Path, datetime]:
    return {
        p: datetime.strptime(p.name, "%Y-%m-%dT%H%M%SZ").replace(tzinfo=UTC)
        for p in sorted((root / "daily").glob("*/*"))
        if p.is_dir()
    }


def _bootstrap(capture: Path) -> Row:
    raw = gzip.decompress((capture / "bootstrap-static.json.gz").read_bytes())
    loaded: Row = json.loads(raw)
    return loaded


def codes_out(root: Path, moment: datetime) -> set[int]:
    """Codes V3 treats as out, from the last daily capture before ``moment``."""
    captures = _captures(root)
    source = max((p for p, t in captures.items() if t < moment), key=lambda p: captures[p])
    if (moment - captures[source]).total_seconds() > 2 * DAY:
        raise ValueError(f"no capture within two days of {moment.isoformat()}")
    return {
        e["code"]
        for e in _bootstrap(source)["elements"]
        if availability_multiplier(e["status"], e["chance_of_playing_next_round"]) < 0.25
    }


def deadline_flags(root: Path) -> dict[int, set[int]]:
    """Players known to be out before each completed 2026-27 deadline, by gameweek."""
    return {
        event["id"]: codes_out(root, datetime.fromisoformat(event["deadline_time"]))
        for event in _bootstrap(max(_captures(root)))["events"]
        if event["finished"]
    }


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=REPO, check=True, capture_output=True, text=True
    ).stdout.strip()


def verdict(ci: Sequence[float]) -> str:
    return "SUPPORTED" if ci[0] > 0 else "REFUTED" if ci[1] < 0 else "INCONCLUSIVE"


def slope_ci(term: dict[str, float]) -> tuple[float, float]:
    return term["estimate"] - 1.96 * term["se"], term["estimate"] + 1.96 * term["se"]


def evaluate(league: League, config: Row, snapshots: Path) -> Row:
    held_out = replay(league, config["held_out_seasons"])
    overall = score(held_out, config["arms"], config["bootstrap_draws"])
    flagged = replay(league, ["2026-27"], deadline_flags(snapshots))
    gate = overall["key_player_vs_v3_rule"]
    replaces = verdict(gate["xg"]["ci95"])
    if replaces == "SUPPORTED" and gate["goals"]["mean_gain"] < 0:
        replaces = "INCONCLUSIVE"
    return {
        "verdicts": {
            "P1_lineup_value_is_real": verdict(slope_ci(overall["slopes"]["xi_value"]["log_xi"])),
            "P2_absence_moves_the_match": verdict(
                slope_ci(overall["slopes"]["key_player"]["log_remaining"])
            ),
            "P3_player_credit_beats_v3_headcount": replaces,
        },
        "held_out": overall,
        "by_season": {
            s: score([r for r in held_out if r["season"] == s], config["arms"], 2000)
            for s in config["held_out_seasons"]
        },
        "deadline_flags_2026_27": score(flagged, config["arms"], config["bootstrap_draws"]),
    }


def _outcome(home: float, away: float) -> tuple[float, float, float]:
    grid = dixon_coles_nb_grid(home, away, r=ENGINE.nb_dispersion_r, rho=ENGINE.dc_rho)
    n = range(len(grid))
    win = math.fsum(grid[x][y] for x in n for y in n if x > y)
    draw = math.fsum(grid[x][x] for x in n)
    return win, draw, 1.0 - win - draw


def report(
    con: duckdb.DuckDBPyConnection, league: League, config: Row, as_of: datetime, snapshots: Path
) -> Row:
    """Every club's most critical creators and what losing each does to the next match.

    Attack only: the defensive coefficient did not replicate on the held-out seasons.
    """
    season = config["report_season"]
    bind = {"as_of": as_of}
    players = _rows(
        con,
        f"""{_LIVE} SELECT code, web_name, position pos, team_code team, now_cost "value", status
        FROM (SELECT *, row_number() OVER (PARTITION BY code ORDER BY known_at DESC) rn
              FROM stg_live_player_version WHERE season = '{season}' AND known_at <= $as_of) p
        JOIN team USING (season, team_id) WHERE rn = 1 AND position IN ('GK','DEF','MID','FWD')""",
        bind,
    )
    names = {
        r["team_code"]: r["short_name"]
        for r in _rows(
            con,
            "SELECT DISTINCT team_code, short_name FROM stg_live_team_version "
            f"WHERE season = '{season}' AND known_at <= $as_of",
            bind,
        )
    }
    upcoming = _rows(
        con,
        f"""{_LIVE} SELECT f.gw, f.fixture, epoch(f.kickoff_time) ko, h.team_code home,
        a.team_code away FROM fx f JOIN team h ON h.season = f.season AND h.team_id = team_h
        JOIN team a ON a.season = f.season AND a.team_id = team_a
        WHERE f.season = '{season}' AND f.gw = $gw ORDER BY ko, fixture""",
        bind | {"gw": config["report_gw"]},
    )
    attack = config["arms"]["key_player"]["log_remaining"]
    coefficients = AbsenceCoefficients(attack=attack, defence=0.0)
    cutoff = as_of.timestamp()
    engine = league.engine(season, cutoff)
    out = codes_out(snapshots, as_of)
    clubs = []
    for match in upcoming:
        mp = league.predict(
            engine, season, match["gw"], match["fixture"], match["home"], match["away"]
        )
        for team, opponent, own, other, home in (
            (match["home"], match["away"], mp.lambda_home, mp.lambda_away, True),
            (match["away"], match["home"], mp.lambda_away, mp.lambda_home, False),
        ):
            roster = {r["code"]: r for r in players if r["team"] == team}
            state = league.club_state(team, season, cutoff, roster)
            shares = credit_shares(state["squad"])
            base = _outcome(own, other)
            listed = []
            for p in state["squad"]:
                if p.code not in roster:
                    continue
                effect = absence_effect(state["squad"], {p.code}, coefficients)
                after = _outcome(own * effect.own_rate, other)
                listed.append(
                    {
                        "code": p.code,
                        "name": roster[p.code]["web_name"],
                        "position": p.position,
                        "status": roster[p.code]["status"],
                        "start_share": p.start_share,
                        "xgi_per_90": p.xgi_per_90,
                        "credit_share": shares[p.code],
                        "own_rate_change_pct": 100.0 * (effect.own_rate - 1.0),
                        "win_change_pp": 100.0 * (after[0] - base[0]),
                        "league_points_change": 3 * (after[0] - base[0]) + after[1] - base[1],
                    }
                )
            listed.sort(key=lambda r: (-float(r["credit_share"]), r["code"]))
            # Creditless absentees (long out, or never started) are already in the rating.
            missing = {c for c in out if c in roster and shares.get(c, 0.0) >= 0.01}
            headcount = absence_features(state, missing & state["regulars"].keys())["v3_attack"]
            joint = absence_effect(state["squad"], missing, coefficients)
            clubs.append(
                {
                    "team_code": team,
                    "team": names[team],
                    "opponent": names[opponent],
                    "home": home,
                    "expected_goals": own,
                    "win_probability": base[0],
                    "missing_now": {
                        "names": [r["name"] for r in listed if r["code"] in missing],
                        "lost_credit": joint.lost_credit,
                        "own_rate_change_pct": 100.0 * (joint.own_rate - 1.0),
                        "v3_rule_change_pct": 100.0
                        * (math.exp(V3_FIXED["v3_attack"] * headcount) - 1.0),
                    },
                    "players": listed[: config["report_players"]],
                }
            )
    return {
        "as_of": as_of.isoformat(),
        "season": season,
        "gw": config["report_gw"],
        "attack_coefficient": attack,
        "clubs": sorted(clubs, key=lambda c: c["team"]),
    }


NOTICE_KEY_PLAYERS = 5
NOTICE_BANDS = {"under_10": (1e-9, 0.1), "10_to_20": (0.1, 0.2), "20_plus": (0.2, math.inf)}


def notice_lost_share(
    league: League, season: str, fixture: int, team: int, cutoff: float
) -> float | None:
    """Share of the club's five key players who then played zero minutes.

    The definition used by ``dashboard/src/lib/keyPlayers.ts``: xG + xA over the club's total
    in the matches the player appeared in, current season only. ``None`` before the club has
    four matches with measured xG, when the dashboard shows nothing.
    """
    history = [
        league.lineups[(season, m["fixture"], team)]
        for m in league.by_team[team]
        if m["season"] == season and m["ko"] < cutoff and m["xg"] is not None
    ]
    if len(history) < MIN_PRIOR_MATCHES:
        return None
    own: dict[int, float] = defaultdict(float)
    club: dict[int, float] = defaultdict(float)
    starts: dict[int, int] = defaultdict(int)
    for sheet in history:
        involvement = math.fsum(r["xg"] + r["xa"] for r in sheet.values())
        for code, r in sheet.items():
            if r["minutes"]:
                own[code] += r["xg"] + r["xa"]
                club[code] += involvement
                starts[code] += r["starts"]
    roster = league.lineups[(season, fixture, team)]
    needed = min(4, len(history) // 2)
    shares = sorted(
        (-own[c] / club[c], c) for c in own if club[c] > 0 and starts[c] >= needed and c in roster
    )
    return -math.fsum(s for s, c in shares[:NOTICE_KEY_PLAYERS] if roster[c]["minutes"] == 0)


def notice(league: League, seasons: Sequence[str], draws: int = 2000) -> Row:
    """Output relative to V3's rate, against sides with all five key players. Descriptive."""
    sides = replay(league, seasons)
    cutoffs: dict[tuple[str, int], float] = defaultdict(lambda: math.inf)
    for m in league.matches:
        cutoffs[(m["season"], m["gw"])] = min(cutoffs[(m["season"], m["gw"])], m["ko"])
    for r in sides:
        cutoff = cutoffs[(r["season"], r["gw"])]
        r["lost"] = notice_lost_share(league, r["season"], r["fixture"], r["team"], cutoff)
    sides = [r for r in sides if r["lost"] is not None]
    complete = [r for r in sides if r["lost"] == 0.0]

    def change(band: Sequence[Row], target: str) -> Row:
        clusters: dict[tuple[str, int], list[float]] = defaultdict(lambda: [0.0] * 4)
        for offset, rows in ((0, band), (2, complete)):
            for r in rows:
                cell = clusters[(r["season"], r["fixture"])]
                cell[offset] += r[target]
                cell[offset + 1] += r["rate"]

        def pct(cells: Sequence[list[float]]) -> float:
            y, rate, y0, rate0 = (math.fsum(c[i] for c in cells) for i in range(4))
            return 100.0 * (y / rate / (y0 / rate0) - 1.0)

        cells = list(clusters.values())
        rng = random.Random(20261230)
        means = sorted(pct(rng.choices(cells, k=len(cells))) for _ in range(draws))
        return {
            "change_pct": pct(cells),
            "ci95": [means[int(0.025 * draws)], means[int(0.975 * draws) - 1]],
        }

    bands: Row = {}
    for name, (low, high) in NOTICE_BANDS.items():
        band = [r for r in sides if low <= r["lost"] < high]
        bands[name] = {"sides": len(band), **{t: change(band, t) for t in ("xg", "goals")}}
    return {"seasons": list(seasons), "complete_sides": len(complete), "lost_share": bands}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("command", choices=("develop", "evaluate", "report", "notice"))
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--snapshots", type=Path, default=REPO / "snapshots")
    parser.add_argument("--as-of", type=datetime.fromisoformat, default=None)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)
    as_of = args.as_of or datetime.now(UTC)
    if as_of.utcoffset() is None:
        parser.error("--as-of needs a UTC offset")
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    out = args.out
    if args.command == "evaluate":
        out = RESULT
        if RESULT.exists():
            parser.error(f"{RESULT} exists: the held-out seasons are scored once")
        if git("status", "--porcelain"):
            parser.error("evaluation needs a clean worktree")
    con = duckdb.connect(str(args.db), read_only=True)
    con.execute("SET TimeZone = 'UTC'")
    league = League(con, as_of)
    if args.command == "develop":
        sides = replay(league, config["development_seasons"])
        document: Row = {
            "sides": len(sides),
            "arms": develop(sides),
            "estimates": {a: fit(sides, t, "xg") for a, t in ARMS.items()},
            "in_sample": score(sides, develop(sides), 2000),
        }
    elif args.command == "evaluate":
        document = {
            "name": config["name"],
            "commit": git("rev-parse", "HEAD"),
            "evaluated_at": datetime.now(UTC).isoformat(),
            "arms": config["arms"],
            **evaluate(league, config, args.snapshots),
        }
    elif args.command == "notice":
        document = notice(league, SEASONS[1:])
    else:
        document = report(con, league, config, as_of, args.snapshots)
    text = json.dumps(document, indent=2, allow_nan=False, ensure_ascii=False) + "\n"
    if out is None:
        print(text)
    else:
        with out.open("x", encoding="utf-8") as handle:
            handle.write(text)
        print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
