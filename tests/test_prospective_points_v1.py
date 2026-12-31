"""Offline tests for the prospective full-points xP job.

In-memory database, a synthetic 2026/27 roster (via the live loader), synthetic prior history, and
synthetic team-match history for the prospective Stage A prediction. No network. The job is
development-only; these tests check mechanics -- row accounting, valid distributions, the
availability overlay, reproducibility, multi-gameweek totals, and provenance -- never a promotion.
"""

from __future__ import annotations

import math
import subprocess
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

import duckdb
import pytest

from fpl.config import load_phase2_evaluation, repo_root
from fpl.ingest.live_snapshot import capture_payload, write_capture
from fpl.jobs import prospective_points_v1 as prospective_job
from fpl.jobs.prospective_points_v1 import (
    GW1_2026_27_DEADLINE,
    _expected_points,
    _git_worktree_clean,
    _stage_a_uses_league_average,
    appeared_attack_signals,
    availability_multiplier,
    last_team_code,
    live_bootstrap_snapshot,
    player_metadata_live,
    predict_prospective_points,
    prior_season_appearance_rate,
    resolve_assist_signal_kind,
    resolve_share_signal_kind,
    season_boundary_minutes,
    trailing5_minute_bins,
    trailing_ict,
)
from fpl.storage.db import initialise
from fpl.validate.minutes_baselines import MinuteBins

_XG_COVERED = frozenset({"2023-24", "2024-25", "2025-26"})

AS_OF = GW1_2026_27_DEADLINE
CAPTURE_ID = "cap-2026-08-02"
CAPTURED_AT = datetime(2026, 8, 2, 8, tzinfo=UTC)
_HISTORY_BASE = datetime(2025, 8, 1, tzinfo=UTC)

# team_id -> team_code, shared by the bootstrap payload and the seeded archive dimension so the
# prospective Stage A prediction keys line up across the season boundary.
TEAM_CODE = {1: 101, 2: 102, 3: 103}


def _teams(*ids: int) -> list[dict[str, object]]:
    return [{"id": i, "code": TEAM_CODE[i], "name": f"T{i}", "short_name": f"T{i}"} for i in ids]


def _player(
    pid: int,
    code: int,
    element_type: int,
    team: int,
    *,
    status: str = "a",
    chance: int | None = None,
    selected_by_percent: str | None = None,
) -> dict[str, object]:
    return {
        "id": pid,
        "code": code,
        "web_name": f"P{code}",
        "element_type": element_type,
        "team": team,
        "now_cost": 55,
        "selected_by_percent": selected_by_percent,
        "status": status,
        "chance_of_playing_next_round": chance,
    }


def _fixture(fid: int, team_h: int, team_a: int, *, event: int = 1) -> dict[str, object]:
    return {
        "id": fid,
        "code": 9000 + fid,
        "event": event,
        "finished": False,
        "kickoff_time": f"2026-08-{21 + event}T14:00:00Z",
        "team_h": team_h,
        "team_a": team_a,
        "team_h_difficulty": 3,
        "team_a_difficulty": 3,
        "pulse_id": 7000 + fid,
    }


def _bootstrap(
    teams: list[dict[str, object]], players: list[dict[str, object]]
) -> dict[str, object]:
    return {
        "events": [
            {
                "id": 1,
                "name": "Gameweek 1",
                "deadline_time": "2026-08-21T17:30:00Z",
                "finished": False,
            },
            {
                "id": 2,
                "name": "Gameweek 2",
                "deadline_time": "2026-08-28T17:30:00Z",
                "finished": False,
            },
        ],
        "teams": teams,
        "elements": players,
    }


def _load_registry(con, teams, players, fixtures) -> None:
    write_capture(
        con,
        [
            capture_payload("bootstrap-static", _bootstrap(teams, players)),
            capture_payload("fixtures", fixtures),
        ],  # type: ignore[arg-type]
        season="2026-27",
        gw=1,
        mode="daily",
        captured_at=CAPTURED_AT,
        capture_id=CAPTURE_ID,
    )


def _seed_dim_team(con) -> None:
    rows = [
        ("2025-26", tid, code, f"T{tid}", f"T{tid}", 1000 + tid) for tid, code in TEAM_CODE.items()
    ]
    con.executemany(
        "INSERT INTO mart_dim_team (season, team_id, team_code, team_name, short_name, pulse_id) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        rows,
    )


def _seed_history(con, *, players: list[tuple[int, str, int, int, bool]], n_gw: int = 14) -> None:
    """`n_gw` observed 2025-26 gameweeks (>=14 exercises nested selection), strictly before AS_OF.

    Each `players` entry is (code, position, team_id, opponent_team_id, was_home). Rows carry goals,
    assists, bps, bonus, influence and creativity so every component (and the BPS residual) has real
    training signal; team-match history for the same fixtures feeds the prospective Stage A fit.
    """
    pf_rows: list[tuple[object, ...]] = []
    tm_rows: list[tuple[object, ...]] = []
    seen_team_fixture: set[tuple[int, int]] = set()
    for gw in range(1, n_gw + 1):
        kickoff = _HISTORY_BASE + timedelta(days=7 * gw)
        fixture = 900 + gw
        for code, position, team, opponent, was_home in players:
            minutes = 90 if gw % 2 == 0 else 60
            goals = 1 if (position in {"MID", "FWD"} and gw % 3 == 0) else 0
            assists = 1 if (position == "MID" and gw % 4 == 0) else 0
            xa = {"MID": 0.30, "FWD": 0.10, "DEF": 0.15, "GK": 0.0}[position]
            pf_rows.append(
                (
                    "2025-26",
                    gw,
                    fixture,
                    kickoff,
                    code,
                    position,
                    team,
                    opponent,
                    was_home,
                    minutes,
                    goals,
                    assists,
                    0,
                    1,
                    2 if position == "GK" else 0,
                    0,
                    18 + goals * 6,
                    gw % 3,
                    20.0 + gw,
                    15.0 + gw,
                    10.0 + gw,
                    xa,
                )
            )
            key = (team, fixture)
            if key not in seen_team_fixture:
                seen_team_fixture.add(key)
                tm_rows.append(
                    ("2025-26", gw, fixture, kickoff, team, opponent, was_home, 1, 1, 1.2, 1.1, 3)
                )
    con.executemany(
        """
        INSERT INTO mart_fact_player_fixture
            (season, gw, fixture, kickoff_time, code, position, team_id, opponent_team_id,
             was_home, minutes, goals_scored, assists, clean_sheets, goals_conceded, saves,
             penalties_saved, bps, bonus, influence, creativity, threat, expected_assists)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        pf_rows,
    )
    con.executemany(
        """
        INSERT INTO mart_fact_team_match
            (season, gw, fixture, kickoff_time, team_id, opponent_team_id, was_home,
             goals_for, goals_against, team_xg, team_xgc, fdr)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        tm_rows,
    )


def _basic_db(players, fixtures, history):
    con = initialise(":memory:")
    team_ids = sorted({t for f in fixtures for t in (f["team_h"], f["team_a"])})
    _load_registry(con, _teams(*team_ids), players, fixtures)
    _seed_dim_team(con)
    _seed_history(con, players=history)
    return con


def test_emits_full_distribution_per_player_fixture() -> None:
    con = _basic_db(
        players=[_player(11, 1001, 3, 1), _player(12, 1002, 4, 2)],
        fixtures=[_fixture(501, 1, 2)],
        history=[(1001, "MID", 1, 2, True), (1002, "FWD", 2, 1, False)],
    )
    try:
        result = predict_prospective_points(
            con, as_of=AS_OF, season="2026-27", gw_from=1, gw_to=1, db_path=None, repo=repo_root()
        )
        assert result.roster_size == 2
        assert result.fixture_count == 1
        assert len(result.records) == 2
        assert {r.code for r in result.records} == {1001, 1002}
        for r in result.records:
            assert abs(sum(r.distribution) - 1.0) < 1e-9
            assert r.expected_points > 0.0
            assert abs(r.expected_points - _expected_points(r.distribution)) < 1e-12
            assert r.expected_bonus >= 0.0
            # both scheduled teams have archive history -> Stage A predicted, not league fallback
            assert r.stage_a_league_average_team is False
        assert set(result.component_names) == {
            "minutes",
            "goals",
            "assists",
            "team_clean_sheet",
            "saves",
            "defensive_contribution",
            "bonus",
        }
        # Per-player totals reconcile with the per-record expected points.
        totals = {t.code: t for t in result.player_totals}
        assert totals[1001].fixtures == 1
        assert (
            abs(
                totals[1001].expected_points
                - _expected_points(next(r for r in result.records if r.code == 1001).distribution)
            )
            < 1e-12
        )
        expected_head = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=repo_root(),
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        assert result.commit_sha == expected_head
        assert result.worktree_clean is _git_worktree_clean(repo_root())
        assert result.config_sha256 is not None and len(result.config_sha256) == 64
        assert result.archive_sha256 is None
    finally:
        con.close()


def test_availability_overlay_scales_expected_points_only() -> None:
    con = _basic_db(
        players=[
            _player(11, 1001, 3, 1, status="a"),
            _player(12, 1002, 4, 2, status="i"),
            _player(13, 1003, 3, 2, status="d", chance=25),
        ],
        fixtures=[_fixture(501, 1, 2)],
        history=[
            (1001, "MID", 1, 2, True),
            (1002, "FWD", 2, 1, False),
            (1003, "MID", 2, 1, False),
        ],
    )
    try:
        result = predict_prospective_points(
            con, as_of=AS_OF, season="2026-27", gw_from=1, gw_to=1, db_path=None, repo=None
        )
        by_code = {r.code: r for r in result.records}
        # Available: overlay is a no-op.
        assert by_code[1001].availability_multiplier == 1.0
        assert by_code[1001].availability_adjusted_points == by_code[1001].expected_points
        # Injured: overlay zeroes the adjusted total but leaves the raw distribution/expectation.
        assert by_code[1002].availability_multiplier == 0.0
        assert by_code[1002].expected_points > 0.0
        assert by_code[1002].availability_adjusted_points == 0.0
        # Doubtful with a published chance: scaled by chance/100.
        assert by_code[1003].availability_multiplier == 0.25
        assert (
            abs(by_code[1003].availability_adjusted_points - 0.25 * by_code[1003].expected_points)
            < 1e-12
        )
    finally:
        con.close()


def test_reproducible_bit_for_bit() -> None:
    def run():
        con = _basic_db(
            players=[_player(11, 1001, 3, 1), _player(12, 1002, 4, 2)],
            fixtures=[_fixture(501, 1, 2)],
            history=[(1001, "MID", 1, 2, True), (1002, "FWD", 2, 1, False)],
        )
        try:
            return predict_prospective_points(
                con, as_of=AS_OF, season="2026-27", gw_from=1, gw_to=1, db_path=None, repo=None
            )
        finally:
            con.close()

    a = {r.code: r.distribution for r in run().records}
    b = {r.code: r.distribution for r in run().records}
    assert a.keys() == b.keys()
    for code in a:
        assert a[code] == b[code]


def test_multi_gameweek_horizon_totals() -> None:
    # Team 1 plays GW1 and GW2; team 2 plays only GW1. The horizon total sums a player's fixtures.
    con = _basic_db(
        players=[_player(11, 1001, 3, 1), _player(12, 1002, 4, 2)],
        fixtures=[_fixture(501, 1, 2, event=1), _fixture(502, 1, 3, event=2)],
        history=[(1001, "MID", 1, 2, True), (1002, "FWD", 2, 1, False)],
    )
    try:
        result = predict_prospective_points(
            con, as_of=AS_OF, season="2026-27", gw_from=1, gw_to=2, db_path=None, repo=None
        )
        totals = {t.code: t for t in result.player_totals}
        assert totals[1001].fixtures == 2
        assert totals[1002].fixtures == 1
        per_player_records = [r.expected_points for r in result.records if r.code == 1001]
        assert len(per_player_records) == 2
        assert abs(totals[1001].expected_points - sum(per_player_records)) < 1e-12
        # Totals are ranked descending by raw expected points.
        ordered = [t.expected_points for t in result.player_totals]
        assert ordered == sorted(ordered, reverse=True)
    finally:
        con.close()


def test_team_coupled_v3_is_default_and_differs_from_independent_v1() -> None:
    # A club with two attackers: the team-coupled path (V3, default) allocates the Stage A team
    # total between them, so at least one player's distribution differs from the independent V1.
    def run(attacking: str):
        con = _basic_db(
            players=[_player(11, 1001, 3, 1), _player(12, 1002, 4, 1), _player(13, 1003, 4, 2)],
            fixtures=[_fixture(501, 1, 2)],
            history=[
                (1001, "MID", 1, 2, True),
                (1002, "FWD", 1, 2, True),
                (1003, "FWD", 2, 1, False),
            ],
        )
        try:
            return predict_prospective_points(
                con,
                as_of=AS_OF,
                season="2026-27",
                gw_from=1,
                gw_to=1,
                attacking=attacking,
                db_path=None,
                repo=None,
            )
        finally:
            con.close()

    v3 = run("v3")
    v1 = run("v1")
    assert v3.attacking_mode == "v3"
    assert v1.attacking_mode == "v1"
    # Default is the team-coupled path.
    default = run("v3")
    assert default.attacking_mode == "v3"
    v3_pts = {r.code: r.expected_points for r in v3.records}
    v1_pts = {r.code: r.expected_points for r in v1.records}
    assert v3_pts.keys() == v1_pts.keys()
    assert any(abs(v3_pts[c] - v1_pts[c]) > 1e-9 for c in v3_pts)
    # Both modes still produce valid distributions.
    for r in list(v3.records) + list(v1.records):
        assert abs(sum(r.distribution) - 1.0) < 1e-9


def test_rejects_unknown_attacking_mode() -> None:
    con = _basic_db(
        players=[_player(11, 1001, 3, 1), _player(12, 1002, 4, 2)],
        fixtures=[_fixture(501, 1, 2)],
        history=[(1001, "MID", 1, 2, True), (1002, "FWD", 2, 1, False)],
    )
    try:
        import pytest

        with pytest.raises(ValueError, match="attacking must be"):
            predict_prospective_points(
                con, as_of=AS_OF, season="2026-27", attacking="v2", db_path=None, repo=None
            )
    finally:
        con.close()


def test_season_boundary_minutes_lifts_rested_nailed_starter() -> None:
    # Model says a 0.55 chance of not playing (rested in dead rubbers), but the player was nailed
    # last season (0.92). At an August target the correction blends 0.7*long + 0.3*recent.
    dist = (0.55, 0.05, 0.10, 0.30)
    out = season_boundary_minutes(dist, prior_rate=0.92, prior_n=38, target_month=8)
    assert abs(sum(out) - 1.0) < 1e-12
    p_play = 1.0 - out[0]
    assert abs(p_play - (0.7 * 0.92 + 0.3 * 0.45)) < 1e-9
    # The when-playing minute shape (ratios among the playing bins) is preserved.
    assert abs(out[3] / out[2] - dist[3] / dist[2]) < 1e-9
    assert abs(out[2] / out[1] - dist[2] / dist[1]) < 1e-9


def test_season_boundary_minutes_is_a_noop_off_boundary_or_without_history() -> None:
    dist = (0.55, 0.05, 0.10, 0.30)
    # In-season month: weight is zero, distribution unchanged.
    assert season_boundary_minutes(dist, prior_rate=0.92, prior_n=38, target_month=1) == dist
    # Too few prior-season rows to trust the long rate.
    assert season_boundary_minutes(dist, prior_rate=0.92, prior_n=3, target_month=8) == dist
    # No prior-season rate at all.
    assert season_boundary_minutes(dist, prior_rate=None, prior_n=0, target_month=8) == dist


def test_trailing5_minute_bins_equal_weights_the_last_five() -> None:
    # _seed_history alternates 90 (even gw) / 60 (odd gw); with n_gw=14 the last five rows by
    # kickoff are gw10..14 = [90, 60, 90, 60, 90] -> three 90s (bin 3), two 60s (bin 2).
    con = _basic_db(
        players=[_player(11, 1001, 3, 1)],
        fixtures=[_fixture(501, 1, 2)],
        history=[(1001, "MID", 1, 2, True)],
    )
    try:
        bins = MinuteBins.from_config(load_phase2_evaluation())
        # alpha=0.0 isolates the windowing from the shrinkage, which is what this test is about.
        result = trailing5_minute_bins(con, AS_OF, bins, alpha=0.0)
        dist, n = result[1001]
        assert n == 5
        assert abs(sum(dist) - 1.0) < 1e-12
        # Equal weight (not recency): 3/5 at the 90 bin, 2/5 at the 60-89 bin, no DNP mass. A
        # recency weight would push the 90 bin above 0.6 (the most recent row is a 90); equal
        # weighting fixes it at exactly 0.6 -- the mechanism that stops a dead-rubber final
        # gameweek from dominating the appearance estimate.
        assert dist == (0.0, 0.0, 0.4, 0.6)
    finally:
        con.close()


def _seed_stale_history(con) -> None:
    """Two archived seasons for three eligibility regimes of the owner's trailing rule.

    2001 is the stale mover (only 2023-24 rows at club 101, current club 102 -- the measured
    Hamer pattern), 2002 the same-club veteran (2023-24 AND 2024-25 rows at his current club
    102), 2003 the recent mover (only frontier-season 2024-25 rows at former club 101, current
    club 102). The frontier season at AS_OF is "2024-25", the latest archived season label.
    ICT values separate seasons cleanly: 40 in 2023-24, 20 in 2024-25.
    """
    con.executemany(
        "INSERT INTO mart_dim_team (season, team_id, team_code, team_name, short_name, pulse_id) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        [
            ("2023-24", 1, 101, "T1", "T1", 1001),
            ("2023-24", 2, 102, "T2", "T2", 1002),
            ("2024-25", 1, 101, "T1", "T1", 1001),
            ("2024-25", 2, 102, "T2", "T2", 1002),
        ],
    )
    rows: list[tuple[object, ...]] = []
    for season, year, gw, code, team_id, influence in [
        # 2001: six stale rows at club 101 in 2023-24 only
        *[("2023-24", 2023, gw, 2001, 1, 40.0) for gw in range(1, 7)],
        # 2002: three old rows + five frontier rows, all at his current club 102
        *[("2023-24", 2023, gw, 2002, 2, 40.0) for gw in range(1, 4)],
        *[("2024-25", 2024, gw, 2002, 2, 20.0) for gw in range(1, 6)],
        # 2003: five frontier rows at former club 101
        *[("2024-25", 2024, gw, 2003, 1, 20.0) for gw in range(1, 6)],
    ]:
        kickoff = datetime(year, 9, 1, tzinfo=UTC) + timedelta(days=7 * gw)
        rows.append(
            (
                season,
                gw,
                900 + gw,
                kickoff,
                code,
                "MID",
                team_id,
                3 - team_id,
                True,
                90,
                0,
                0,
                0,
                0,
                0,
                0,
                20,
                0,
                influence,
                influence,
                10.0,
                0.20,
                0.05,
            )
        )
    con.executemany(
        """
        INSERT INTO mart_fact_player_fixture
            (season, gw, fixture, kickoff_time, code, position, team_id, opponent_team_id,
             was_home, minutes, goals_scored, assists, clean_sheets, goals_conceded, saves,
             penalties_saved, bps, bonus, influence, creativity, threat, expected_assists,
             expected_goals)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )


_CURRENT_CLUB = {2001: 102, 2002: 102, 2003: 102}


def test_trailing_eligibility_drops_stale_former_club_rows() -> None:
    con = initialise(":memory:")
    _seed_stale_history(con)
    try:
        bins = MinuteBins.from_config(load_phase2_evaluation())
        # ICT: the stale mover is gone; the veteran's OLD rows are at his current club, so they
        # stay eligible and his mean is over both seasons ((3*40 + 5*20)/8 = 27.5).
        ict = trailing_ict(con, AS_OF, current_club=_CURRENT_CLUB)
        assert 2001 not in ict
        assert ict[2002] == (27.5, 27.5)
        assert 2003 in ict
        # prior-season appearance: no trusted rate for the stale mover; the veteran's most
        # recent eligible season is 2024-25, so his rate is over those rows only (n=5).
        prior = prior_season_appearance_rate(con, AS_OF, current_club=_CURRENT_CLUB)
        assert 2001 not in prior
        assert prior[2002] == (1.0, 5)
        # minutes window: the stale mover's May-2024 sequence is not his "last five".
        minutes = trailing5_minute_bins(con, AS_OF, bins, current_club=_CURRENT_CLUB)
        assert 2001 not in minutes
        assert minutes[2003][1] == 5
        # last club: the stale mover has NO last club (cold start, not transfer); the recent
        # mover's last club is his former one (a flagged transfer with a carried share).
        teams = last_team_code(con, AS_OF, current_club=_CURRENT_CLUB)
        assert 2001 not in teams
        assert teams[2002] == 102
        assert teams[2003] == 101
        # share signals: the stale mover carries no attacking history; the veteran keeps every
        # row (both seasons at his current club).
        appeared, pooled = appeared_attack_signals(
            con, AS_OF, kind="expected_goals", current_club=_CURRENT_CLUB
        )
        assert 2001 not in appeared
        assert len(appeared[2002]) == 8
        assert pooled == pytest.approx(0.05)  # every eligible row carries xG 0.05
    finally:
        con.close()


def test_trailing_eligibility_off_keeps_the_frozen_unfiltered_semantics() -> None:
    # The frozen Phase 4 EV backtest adapter calls without current_club: identical inputs must
    # reproduce the unfiltered behaviour of its immutable run (the stale mover counts).
    con = initialise(":memory:")
    _seed_stale_history(con)
    try:
        ict = trailing_ict(con, AS_OF)
        assert 2001 in ict
        assert ict[2002] == ((3 * 40.0 + 5 * 20.0) / 8, (3 * 40.0 + 5 * 20.0) / 8)
        prior = prior_season_appearance_rate(con, AS_OF)
        assert prior[2001] == (1.0, 6)
        assert prior[2002] == (1.0, 5)  # most-recent season per code: 2024-25 rows only
        teams = last_team_code(con, AS_OF)
        assert teams[2001] == 101
    finally:
        con.close()


def test_trailing5_minute_bins_shrinks_an_ever_present_off_certainty() -> None:
    """The default path must never hand the composer a probability of exactly 1.

    A raw count of 5/5 says a nailed starter cannot fail to play. Measured over four archive
    seasons he plays 0.897 of the time, so the raw estimate leaves his distribution with no
    lower tail at all -- the composer's dominant source of under-dispersion.
    """
    con = _basic_db(
        players=[_player(11, 1001, 3, 1)],
        fixtures=[_fixture(501, 1, 2)],
        history=[(1001, "MID", 1, 2, True)],
    )
    try:
        bins = MinuteBins.from_config(load_phase2_evaluation())
        raw, _ = trailing5_minute_bins(con, AS_OF, bins, alpha=0.0)[1001]
        shrunk, _ = trailing5_minute_bins(con, AS_OF, bins)[1001]
        assert raw[0] == 0.0
        assert shrunk[0] > 0.0
        assert abs(sum(shrunk) - 1.0) < 1e-12
        # Shrinkage moves mass toward the prior; it must not invert the observed ordering.
        assert shrunk[3] > shrunk[2] > shrunk[1]
    finally:
        con.close()


# 50 codes x 4,000 rows = 200,000 measured ICT rows, the same order as the real archive's ICT
# population. Verified to actually reproduce the defect: under the previous `GROUP BY avg()` this
# shape returns a different exact mean for 38 of the 50 codes at 2, 4, and 8 threads versus 1. A
# smaller or differently-shaped table does NOT split the aggregate and would pass against the
# defect, so these dimensions are load-bearing rather than arbitrary.
_ICT_CODES = 50
_ICT_ROWS_PER_CODE = 4_000


def _ict_determinism_db(
    *, codes: int = _ICT_CODES, rows_per_code: int = _ICT_ROWS_PER_CODE
) -> duckdb.DuckDBPyConnection:
    """An archive-shaped ICT history big enough for DuckDB to parallelise the aggregate.

    The values are deliberately not representable in binary and vary per row: a column of
    identical or exactly-representable values sums identically in any order, so it would pass
    against the very defect this exists to catch.
    """
    con = initialise(":memory:")
    con.execute("""
        CREATE OR REPLACE TABLE mart_fact_player_fixture (
            season VARCHAR,
            gw INT,
            fixture INT,
            kickoff_time TIMESTAMPTZ,
            code INT,
            minutes INT,
            influence DOUBLE,
            creativity DOUBLE
        )
    """)
    con.execute(
        """
        INSERT INTO mart_fact_player_fixture
        SELECT
            '2025-26' AS season,
            (r % 38) + 1 AS gw,
            r AS fixture,
            TIMESTAMPTZ '2025-08-01 12:00:00+00' + INTERVAL (r) HOUR AS kickoff_time,
            c AS code,
            90 AS minutes,
            0.1 + (c * 0.0007) + (r * 0.0013) AS influence,
            0.3 + (c * 0.0011) + (r * 0.0017) AS creativity
        FROM range(1, ?) AS t1(c), range(1, ?) AS t2(r)
        """,
        [codes + 1, rows_per_code + 1],
    )
    return con


def _trailing_ict_at_threads(threads: int) -> dict[int, tuple[float, float]]:
    con = _ict_determinism_db()
    try:
        con.execute(f"SET threads TO {threads}")
        return trailing_ict(con, datetime(2030, 1, 1, tzinfo=UTC))
    finally:
        con.close()


def test_trailing_ict_is_bit_identical_across_duckdb_thread_counts() -> None:
    """The ICT map must not depend on how many threads DuckDB happened to use.

    A `GROUP BY avg()` splits the scan across threads and combines the partial sums in completion
    order, so float non-associativity makes the exact value a function of the thread count -- 628
    of 1,777 codes moved between 1 and 8 threads on this archive. This map feeds the BPS residual
    of a pre-registered evaluation, so equality here is exact, not approximate: `pytest.approx`
    would accept precisely the drift being guarded against.
    """
    single = _trailing_ict_at_threads(1)
    assert len(single) == _ICT_CODES

    for threads in (2, 4, 8):
        assert _trailing_ict_at_threads(threads) == single, (
            f"trailing_ict differs at {threads} threads"
        )


def test_trailing_ict_matches_an_exact_reference_reduction() -> None:
    """Pin the reduction itself, not just its stability: ordered rows summed with `math.fsum`."""
    con = _ict_determinism_db(codes=5, rows_per_code=40)
    try:
        rows = con.execute(
            """
            SELECT code, influence, creativity
            FROM mart_fact_player_fixture
            ORDER BY code, kickoff_time, season, fixture
            """
        ).fetchall()
        expected: dict[int, tuple[float, float]] = {}
        by_code: dict[int, list[tuple[float, float]]] = defaultdict(list)
        for code, influence, creativity in rows:
            by_code[int(code)].append((float(influence), float(creativity)))
        for code, values in by_code.items():
            n = len(values)
            expected[code] = (
                math.fsum(v[0] for v in values) / n,
                math.fsum(v[1] for v in values) / n,
            )

        assert trailing_ict(con, datetime(2030, 1, 1, tzinfo=UTC)) == expected
    finally:
        con.close()


def test_trailing_ict_population_and_null_semantics_are_unchanged() -> None:
    """The deterministic reduction must not quietly move the population it averages over.

    Three exclusions and one inclusion, all load-bearing: a NULL `minutes` row is unmeasured; a
    row at or after `as_of` is future knowledge; a row missing either ICT component carries no
    signal and is skipped rather than zero-filled; and a measured zero-minute row still counts.
    """
    con = initialise(":memory:")
    try:
        con.execute("""
            CREATE OR REPLACE TABLE mart_fact_player_fixture (
                season VARCHAR, gw INT, fixture INT, kickoff_time TIMESTAMPTZ,
                code INT, minutes INT, influence DOUBLE, creativity DOUBLE
            )
        """)
        as_of = datetime(2025, 9, 1, tzinfo=UTC)
        con.execute(
            """
            INSERT INTO mart_fact_player_fixture VALUES
                ('2025-26', 1, 1, TIMESTAMPTZ '2025-08-01 12:00:00+00', 7, 90, 10.0, 20.0),
                -- measured zero-minute row: ICT exists, so it counts
                ('2025-26', 2, 2, TIMESTAMPTZ '2025-08-08 12:00:00+00', 7, 0, 20.0, 40.0),
                -- NULL minutes: unmeasured, excluded
                ('2025-26', 3, 3, TIMESTAMPTZ '2025-08-15 12:00:00+00', 7, NULL, 99.0, 99.0),
                -- NULL creativity: no signal, skipped rather than read as zero
                ('2025-26', 4, 4, TIMESTAMPTZ '2025-08-22 12:00:00+00', 7, 90, 99.0, NULL),
                -- at/after as_of: future knowledge, excluded
                ('2025-26', 5, 5, TIMESTAMPTZ '2025-09-01 12:00:00+00', 7, 90, 99.0, 99.0),
                -- a second code, entirely unmeasured, must be absent from the map
                ('2025-26', 1, 6, TIMESTAMPTZ '2025-08-01 12:00:00+00', 8, NULL, 5.0, 5.0)
            """
        )
        result = trailing_ict(con, as_of)
        assert result == {7: (15.0, 30.0)}
    finally:
        con.close()


def test_appearance_rostered_decay_is_default_and_modes_are_validated() -> None:
    con = _basic_db(
        players=[_player(11, 1001, 3, 1), _player(12, 1002, 4, 2)],
        fixtures=[_fixture(501, 1, 2)],
        history=[(1001, "MID", 1, 2, True), (1002, "FWD", 2, 1, False)],
    )
    try:
        default = predict_prospective_points(
            con, as_of=AS_OF, season="2026-27", gw_from=1, gw_to=1, db_path=None, repo=None
        )
        # Default since the 2026-11-21 gate-passing switch; seasonal stays explicitly
        # selectable and bit-for-bit reproducible.
        assert default.appearance_mode == "rostered_decay"
        seasonal = predict_prospective_points(
            con,
            as_of=AS_OF,
            season="2026-27",
            gw_from=1,
            gw_to=1,
            appearance="seasonal",
            db_path=None,
            repo=None,
        )
        assert seasonal.appearance_mode == "seasonal"
        model = predict_prospective_points(
            con,
            as_of=AS_OF,
            season="2026-27",
            gw_from=1,
            gw_to=1,
            appearance="model",
            db_path=None,
            repo=None,
        )
        assert model.appearance_mode == "model"
        for r in list(default.records) + list(model.records) + list(seasonal.records):
            assert abs(sum(r.distribution) - 1.0) < 1e-9

        import pytest

        with pytest.raises(ValueError, match="appearance must be"):
            predict_prospective_points(
                con, as_of=AS_OF, season="2026-27", appearance="nope", db_path=None, repo=None
            )
    finally:
        con.close()


def test_resolve_share_signal_kind() -> None:
    # auto: a future season (after the latest covered) uses xG, as does a covered season.
    assert resolve_share_signal_kind("2026-27", _XG_COVERED, "auto") == "expected_goals"
    assert resolve_share_signal_kind("2024-25", _XG_COVERED, "auto") == "expected_goals"
    # auto: a genuinely pre-xG season falls back to threat.
    assert resolve_share_signal_kind("2021-22", _XG_COVERED, "auto") == "threat"
    # forced modes ignore the season.
    assert resolve_share_signal_kind("2026-27", _XG_COVERED, "threat") == "threat"
    assert resolve_share_signal_kind("2021-22", _XG_COVERED, "xg") == "expected_goals"
    # empty covered set: auto cannot claim an xG era, falls back to threat.
    assert resolve_share_signal_kind("2026-27", frozenset(), "auto") == "threat"


def test_share_signal_mode_is_validated_and_recorded() -> None:
    con = _basic_db(
        players=[_player(11, 1001, 3, 1), _player(12, 1002, 4, 2)],
        fixtures=[_fixture(501, 1, 2)],
        history=[(1001, "MID", 1, 2, True), (1002, "FWD", 2, 1, False)],
    )
    try:
        # Default auto on a future season resolves to xG and is recorded.
        default = predict_prospective_points(
            con, as_of=AS_OF, season="2026-27", gw_from=1, gw_to=1, db_path=None, repo=None
        )
        assert default.share_signal_kind == "expected_goals"
        threat = predict_prospective_points(
            con,
            as_of=AS_OF,
            season="2026-27",
            gw_from=1,
            gw_to=1,
            share_signal="threat",
            db_path=None,
            repo=None,
        )
        assert threat.share_signal_kind == "threat"

        import pytest

        with pytest.raises(ValueError, match="share_signal must be"):
            predict_prospective_points(
                con, as_of=AS_OF, season="2026-27", share_signal="bad", db_path=None, repo=None
            )
    finally:
        con.close()


def test_resolve_assist_signal_kind() -> None:
    assert resolve_assist_signal_kind("2026-27", _XG_COVERED, "auto") == "expected_assists"
    assert resolve_assist_signal_kind("2024-25", _XG_COVERED, "auto") == "expected_assists"
    assert resolve_assist_signal_kind("2021-22", _XG_COVERED, "auto") == "creativity"
    assert resolve_assist_signal_kind("2026-27", _XG_COVERED, "threat") == "creativity"
    assert resolve_assist_signal_kind("2021-22", _XG_COVERED, "xg") == "expected_assists"
    assert resolve_assist_signal_kind("2026-27", frozenset(), "auto") == "creativity"


def test_assists_coupled_is_default_and_differs_from_v1() -> None:
    # Two players of different xA on one club: the coupled path allocates the club's assisted-goal
    # total by xA-share, so at least one player's distribution differs from independent V1.
    def run(mode: str):
        con = _basic_db(
            players=[_player(11, 1001, 3, 1), _player(12, 1002, 4, 1), _player(13, 1003, 4, 2)],
            fixtures=[_fixture(501, 1, 2)],
            history=[
                (1001, "MID", 1, 2, True),
                (1002, "FWD", 1, 2, True),
                (1003, "FWD", 2, 1, False),
            ],
        )
        try:
            return predict_prospective_points(
                con,
                as_of=AS_OF,
                season="2026-27",
                gw_from=1,
                gw_to=1,
                assists=mode,
                db_path=None,
                repo=None,
            )
        finally:
            con.close()

    coupled = run("coupled")
    v1 = run("v1")
    assert coupled.assists_mode == "coupled"
    assert v1.assists_mode == "v1"
    default = run("coupled")
    assert default.assists_mode == "coupled"
    c_pts = {r.code: r.expected_points for r in coupled.records}
    v_pts = {r.code: r.expected_points for r in v1.records}
    assert c_pts.keys() == v_pts.keys()
    assert any(abs(c_pts[c] - v_pts[c]) > 1e-9 for c in c_pts)
    for r in list(coupled.records) + list(v1.records):
        assert abs(sum(r.distribution) - 1.0) < 1e-9

    import pytest

    con = _basic_db(
        players=[_player(11, 1001, 3, 1)],
        fixtures=[_fixture(501, 1, 2)],
        history=[(1001, "MID", 1, 2, True)],
    )
    try:
        with pytest.raises(ValueError, match="assists must be"):
            predict_prospective_points(
                con, as_of=AS_OF, season="2026-27", assists="nope", db_path=None, repo=None
            )
    finally:
        con.close()


def test_availability_multiplier_rules() -> None:
    assert availability_multiplier("a", None) == 1.0
    assert availability_multiplier("i", None) == 0.0
    assert availability_multiplier("s", None) == 0.0
    assert availability_multiplier("u", None) == 0.0
    assert availability_multiplier("n", None) == 0.0
    assert availability_multiplier("d", None) == 0.5  # doubtful, no published percentage
    assert availability_multiplier("d", 75.0) == 0.75  # an explicit chance always wins
    assert availability_multiplier("a", 0.0) == 0.0
    assert availability_multiplier("i", 100.0) == 1.0


def test_bootstrap_metadata_is_selected_at_or_before_forecast_cutoff() -> None:
    con = initialise(":memory:")
    teams = _teams(1, 2)
    before = [_player(11, 1001, 3, 1, selected_by_percent="12.3")]
    _load_registry(con, teams, before, [_fixture(1, 1, 2)])
    future = [_player(11, 1001, 3, 2, status="i", selected_by_percent="99.9")]
    write_capture(
        con,
        [capture_payload("bootstrap-static", _bootstrap(teams, future))],
        season="2026-27",
        gw=1,
        mode="daily",
        captured_at=AS_OF + timedelta(hours=1),
        capture_id="future-capture",
    )
    try:
        snapshot = live_bootstrap_snapshot(con, "2026-27", AS_OF)
        metadata = player_metadata_live(snapshot)[1001]
        assert snapshot.capture_id == CAPTURE_ID
        assert snapshot.known_at == CAPTURED_AT
        assert metadata.team_id == 1
        assert metadata.status == "a"
        assert metadata.selected_by_percent == 12.3
    finally:
        con.close()


def test_cli_refuses_artifact_output_from_dirty_worktree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(prospective_job, "_git_worktree_clean", lambda _repo: False)

    def unexpected_connect(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("dirty-worktree refusal must happen before opening DuckDB")

    monkeypatch.setattr(prospective_job, "connect", unexpected_connect)
    output = tmp_path / "must-not-exist.jsonl"
    assert prospective_job.main(["--output", str(output)]) == 1
    assert not output.exists()


def test_stage_a_league_average_flag_logic_is_pure_over_the_fitted_set() -> None:
    """The flag is pure over (own team, opponent, fitted set) -- no DuckDB. A player on OR facing a
    team_code the fitted Stage A model could not resolve ran on the 1.0x league-average fallback:
    the own team drives his goals via lambda_team and the opponent drives conceded/clean-sheet."""
    known = frozenset({101, 102})
    # Both clubs established -> Stage A resolved, not league-average.
    assert (
        _stage_a_uses_league_average(
            team_code=101,
            opponent_code=102,
            known_team_codes=known,
            opponent_conceded_unresolved=False,
        )
        is False
    )
    # Player's own team is a promoted side (not fitted) -> league-average.
    assert (
        _stage_a_uses_league_average(
            team_code=909,
            opponent_code=102,
            known_team_codes=known,
            opponent_conceded_unresolved=False,
        )
        is True
    )
    # The opponent is a promoted side -> league-average.
    assert (
        _stage_a_uses_league_average(
            team_code=101,
            opponent_code=909,
            known_team_codes=known,
            opponent_conceded_unresolved=False,
        )
        is True
    )
    # A None code (a bootstrap team_id with no team_code) and a conceded distribution that could
    # not be resolved at all both count as league-average too.
    assert (
        _stage_a_uses_league_average(
            team_code=None,
            opponent_code=102,
            known_team_codes=known,
            opponent_conceded_unresolved=False,
        )
        is True
    )
    assert (
        _stage_a_uses_league_average(
            team_code=101,
            opponent_code=102,
            known_team_codes=known,
            opponent_conceded_unresolved=True,
        )
        is True
    )


def test_stage_a_league_average_flagged_for_a_club_without_archive_history() -> None:
    """End-to-end wiring of the fix. Team 3 (code 103) is in the live roster and the GW1 fixture
    but has no team-match history, so the fitted Stage A ratings resolve only codes 101 and 102.
    A player facing team 3 (opponent fallback) and a player on team 3 (own-team fallback) must
    both be flagged league-average. Before the fix the flag was `conceded_dist is None`, which is
    False here (the fallback still produces a distribution), so the flag never fired."""
    con = _basic_db(
        players=[_player(11, 1001, 3, 1), _player(12, 1002, 4, 3)],
        fixtures=[_fixture(501, 1, 3)],
        history=[(1001, "MID", 1, 2, True), (1002, "FWD", 2, 1, False)],
    )
    try:
        result = predict_prospective_points(
            con, as_of=AS_OF, season="2026-27", gw_from=1, gw_to=1, db_path=None, repo=None
        )
        by_code = {r.code: r for r in result.records}
        # Player 1001 (team 1) faces promoted team 3 -> opponent used the league-average rating.
        assert by_code[1001].stage_a_league_average_team is True
        # Player 1002 is ON promoted team 3 -> own team used the league-average rating.
        assert by_code[1002].stage_a_league_average_team is True
    finally:
        con.close()


def test_stage_a_league_average_flag_is_false_when_both_clubs_have_history() -> None:
    """The negative case: two established clubs (both in the fitted ratings) are not flagged."""
    con = _basic_db(
        players=[_player(11, 1001, 3, 1), _player(12, 1002, 4, 2)],
        fixtures=[_fixture(501, 1, 2)],
        history=[(1001, "MID", 1, 2, True), (1002, "FWD", 2, 1, False)],
    )
    try:
        result = predict_prospective_points(
            con, as_of=AS_OF, season="2026-27", gw_from=1, gw_to=1, db_path=None, repo=None
        )
        for record in result.records:
            assert record.stage_a_league_average_team is False
    finally:
        con.close()


# Source-wiring repair tests use synthetic evidence, never historical scored outcomes.
def _live_usage_row(
    con,
    *,
    fixture=800,
    code=1001,
    minutes=0,
    xg=0.0,
    xa=0.0,
    known_at=CAPTURED_AT,
    kickoff=None,
    capture="usage-a",
    team=1,
):
    con.execute(
        """INSERT INTO mart_fact_player_fixture_live
        (season, gw, fixture, kickoff_time, code, position, team_id, opponent_team_id,
         was_home, minutes, starts, expected_goals, expected_assists, goals_scored,
         assists, influence, creativity, threat, known_at, capture_id)
        VALUES ('2026-27', 1, ?, ?, ?, 'MID', ?, 2, true, ?, 0, ?, ?, 0, 0,
                2.0, 3.0, 4.0, ?, ?)""",
        [
            fixture,
            kickoff or AS_OF - timedelta(days=1),
            code,
            team,
            minutes,
            xg,
            xa,
            known_at,
            capture,
        ],
    )


def _usage_db():
    return _basic_db(
        players=[_player(11, 1001, 3, 1), _player(12, 1002, 4, 2)],
        fixtures=[_fixture(501, 1, 2, event=2)],
        history=[(1001, "MID", 1, 2, True), (1002, "FWD", 2, 1, False)],
    )


def test_current_history_reaches_all_trailing_consumers():
    from fpl.jobs.prospective_points_v1 import appeared_assist_signals
    from fpl.validate.prospective_player_history import load_player_history

    con = _usage_db()
    try:
        prior = prior_season_appearance_rate(con, AS_OF, current_club={1001: 101})
        for i in range(3):
            _live_usage_row(
                con,
                fixture=800 + i,
                minutes=0 if i < 2 else 12,
                xg=None,
                xa=0.0,
                kickoff=AS_OF - timedelta(days=3 - i),
            )
        frame = load_player_history(con, AS_OF)
        assert frame.filter(frame["code"] == 1001)["minutes"].tail(5).to_list() == [
            60,
            90,
            0,
            0,
            12,
        ]
        dist, n = trailing5_minute_bins(
            con,
            AS_OF,
            MinuteBins.from_config(load_phase2_evaluation()),
            alpha=0,
            current_club={1001: 101},
            history=frame,
        )[1001]
        assert n == 5
        assert dist == pytest.approx((0.4, 0.2, 0.2, 0.2))
        assert prior_season_appearance_rate(con, AS_OF, current_club={1001: 101}) == prior
        goals, _ = appeared_attack_signals(
            con, AS_OF, kind="expected_goals", current_club={1001: 101}
        )
        assists, _ = appeared_assist_signals(
            con, AS_OF, kind="expected_assists", current_club={1001: 101}
        )
        assert goals[1001][-1][1] is None
        assert assists[1001][-1][1] == 0
        assert len(goals[1001]) == 15  # DNP is excluded only from appeared attack history.
        assert trailing_ict(con, AS_OF, current_club={1001: 101})[1001][0] == pytest.approx(
            (sum(20 + g for g in range(1, 15)) + 6) / 17
        )
        _live_usage_row(con, code=9999, minutes=60)
        assert last_team_code(con, AS_OF, current_club={9999: 101})[9999] == 101
    finally:
        con.close()


def test_history_revisions_future_truncation_and_null_not_duplicates():
    from fpl.validate.prospective_player_history import history_provenance, load_player_history

    con = _usage_db()
    try:
        _live_usage_row(con, minutes=12)
        before = load_player_history(con, AS_OF)
        receipt = history_provenance(con, before, AS_OF)
        _live_usage_row(
            con, minutes=90, capture="future-revision", known_at=AS_OF + timedelta(seconds=1)
        )
        _live_usage_row(con, fixture=801, minutes=90, kickoff=AS_OF + timedelta(days=2))
        _live_usage_row(con, fixture=802, minutes=90, kickoff=AS_OF)
        assert load_player_history(con, AS_OF).write_json() == before.write_json()
        assert history_provenance(con, load_player_history(con, AS_OF), AS_OF) == receipt
        con.execute(
            """INSERT INTO mart_fact_player_fixture
        (season,gw,fixture,kickoff_time,code,position,team_id,opponent_team_id,was_home,minutes)
        VALUES ('2026-27',1,800,?,1001,'MID',1,2,true,90)""",
            [AS_OF - timedelta(days=1)],
        )
        assert load_player_history(con, AS_OF).write_json() == before.write_json()
        _live_usage_row(con, capture="known-null", known_at=AS_OF, minutes=None)
        frame = load_player_history(con, AS_OF)
        assert frame.filter((frame["season"] == "2026-27") & (frame["fixture"] == 800)).is_empty()
    finally:
        con.close()


def test_archive_only_history_matches_empty_live_tables_and_partial_live_schema_fails():
    from fpl.validate.prospective_player_history import load_player_history

    con = _usage_db()
    try:
        con.execute("DELETE FROM stg_live_team_version")
        expected = load_player_history(con, AS_OF)
        assert expected.height and expected["team_code"].null_count() == 0
        con.execute("DROP TABLE stg_live_team_version")
        with pytest.raises(duckdb.CatalogException, match="stg_live_team_version"):
            load_player_history(con, AS_OF)
        con.execute("DROP TABLE mart_fact_player_fixture_live")
        assert load_player_history(con, AS_OF).write_json() == expected.write_json()
    finally:
        con.close()


def test_current_transfer_preserves_fixture_club_and_rejects_contradiction():
    from fpl.validate.prospective_player_history import load_player_history

    con = _usage_db()
    try:
        _live_usage_row(con, minutes=90, team=2)
        assert last_team_code(con, AS_OF, current_club={1001: 101})[1001] == 102
        con.execute(
            "INSERT INTO mart_dim_team (season,team_id,team_code,team_name,short_name) "
            "VALUES ('2026-27',2,999,'wrong','WRG')"
        )
        with pytest.raises(ValueError, match="contradictory"):
            load_player_history(con, AS_OF)
    finally:
        con.close()


def test_live_history_changes_forward_forecast_and_future_rows_do_not():
    con = _usage_db()
    try:

        def predict():
            return predict_prospective_points(
                con,
                as_of=AS_OF,
                gw_from=2,
                gw_to=2,
                draws=100,
                football_environment_primary="disabled",
            )

        old = predict()
        for i in range(5):
            _live_usage_row(con, fixture=800 + i, minutes=0, kickoff=AS_OF - timedelta(days=5 - i))
        new = predict()
        assert new.records != old.records
        assert new.player_history_provenance["live_row_count"] == 5
        _live_usage_row(
            con, fixture=9000, minutes=90, xg=9, xa=9, kickoff=AS_OF + timedelta(days=3)
        )
        _live_usage_row(
            con,
            fixture=800,
            minutes=90,
            xg=9,
            xa=9,
            capture="too-late",
            known_at=AS_OF + timedelta(seconds=1),
        )
        repeat = predict()
        assert repeat.records == new.records
        assert repeat.team_records == new.team_records == old.team_records
        assert repeat.player_history_provenance == new.player_history_provenance
    finally:
        con.close()


def test_shared_bps_projection_preserves_archive_and_skips_missing_labels():
    from fpl.validate.points_harness_v3 import _residual_training_rows
    from fpl.validate.prospective_player_history import load_player_history, residual_training_rows

    con = _usage_db()
    try:
        frame = load_player_history(con, AS_OF)
        assert residual_training_rows(frame) == _residual_training_rows(con, AS_OF)
        _live_usage_row(con, minutes=12)
        assert residual_training_rows(load_player_history(con, AS_OF)) == residual_training_rows(
            frame
        )
    finally:
        con.close()
