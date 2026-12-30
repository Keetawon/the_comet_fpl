"""The key-player study on a synthetic league: leakage, clustering and one-run behaviour."""

import json
import math
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import duckdb
import pytest
from scripts import key_player_study as study

CLUBS = (10, 20, 30, 40)
ROUNDS = (((10, 20), (30, 40)), ((30, 10), (40, 20)), ((10, 40), (20, 30)))
START = datetime(2023, 8, 12, 14, tzinfo=UTC)
NOW = datetime(2024, 6, 1, tzinfo=UTC)
WEEKS = 9


def _league(tamper: int | None = None) -> study.League:
    """Nine weeks, 12 players a club. ``tamper`` rewrites results and minutes from that week."""
    con = duckdb.connect()
    con.execute("SET TimeZone = 'UTC'")
    con.execute(
        """CREATE TABLE mart_dim_team (season TEXT, team_id INT, team_code INT);
        CREATE TABLE mart_fact_team_match (season TEXT, gw INT, fixture INT,
          kickoff_time TIMESTAMPTZ, team_id INT, opponent_team_id INT, was_home BOOL,
          goals_for INT, goals_against INT);
        CREATE TABLE mart_fact_player_fixture (season TEXT, gw INT, fixture INT,
          kickoff_time TIMESTAMPTZ, code INT, position TEXT, team_id INT, minutes INT,
          starts INT, expected_goals DOUBLE, expected_assists DOUBLE, value INT);
        CREATE TABLE mart_fact_player_fixture_live AS
          SELECT *, now() known_at FROM mart_fact_player_fixture;
        CREATE TABLE stg_live_team_version (season TEXT, team_id INT, team_code INT,
          known_at TIMESTAMPTZ);
        CREATE TABLE stg_live_fixture_version (season TEXT, fixture INT, gw INT,
          kickoff_time TIMESTAMPTZ, team_h INT, team_a INT, team_h_score INT,
          team_a_score INT, finished BOOL, known_at TIMESTAMPTZ)"""
    )
    con.executemany(
        "INSERT INTO mart_dim_team VALUES ('2023-24', ?, ?)", [(c // 10, c) for c in CLUBS]
    )
    for week in range(WEEKS):
        changed = tamper is not None and week + 1 >= tamper
        for n, (home, away) in enumerate(ROUNDS[week % 3]):
            fixture, kickoff = 10 * week + n, START + timedelta(days=7 * week, hours=n)
            score = (9, 0) if changed else ((week + n) % 3, week % 2)
            for team, opp, at_home, gf, ga in (
                (home, away, True, *score),
                (away, home, False, *score[::-1]),
            ):
                con.execute(
                    "INSERT INTO mart_fact_team_match VALUES ('2023-24',?,?,?,?,?,?,?,?)",
                    [week + 1, fixture, kickoff, team // 10, opp // 10, at_home, gf, ga],
                )
                for i in range(12):
                    position = "GK" if i == 0 else "DEF" if i < 5 else "MID" if i < 9 else "FWD"
                    # The leading forward misses week 6; the twelfth player deputises.
                    out = i == (6 if changed else 10 if week == 5 else 11)
                    minutes = 0 if out else 90
                    xg = 3.0 if changed else 0.0 if out or i < 5 else 0.05 * i
                    con.execute(
                        "INSERT INTO mart_fact_player_fixture VALUES "
                        "('2023-24',?,?,?,?,?,?,?,?,?,?,?)",
                        [
                            *(week + 1, fixture, kickoff, team * 100 + i, position, team // 10),
                            *(minutes, int(minutes > 0), xg, xg / 2, 50 + i),
                        ],
                    )
    return study.League(con, NOW)


def _inputs(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    outcomes = {"goals", "xg"}
    return [{k: v for k, v in r.items() if k not in outcomes} for r in rows]


def test_future_results_cannot_reach_an_earlier_week() -> None:
    original = [r for r in study.replay(_league(), ["2023-24"]) if r["gw"] < 7]
    changed = [r for r in study.replay(_league(tamper=7), ["2023-24"]) if r["gw"] < 7]
    assert original
    assert original == changed


def test_the_scored_week_contributes_only_its_team_sheet() -> None:
    league = _league()
    flags = {7: set[int]()}
    original = study.replay(league, ["2023-24"], flags)
    changed = study.replay(_league(tamper=7), ["2023-24"], flags)
    # Announced elevens are the one deliberate same-week input, used only by ``xi_value``.
    drop = {"log_xi"}
    assert [{k: v for k, v in r.items() if k not in drop} for r in _inputs(original)] == [
        {k: v for k, v in r.items() if k not in drop} for r in _inputs(changed)
    ]


def test_the_leader_is_missed_and_both_rules_see_the_same_absentee() -> None:
    rows = [r for r in study.replay(_league(), ["2023-24"]) if r["gw"] == 6]
    assert len(rows) == 4
    for r in rows:
        assert r["leader_missing"] == 1.0
        assert r["v3_attack"] == pytest.approx(0.22)
        assert r["log_remaining"] < 0.0
        assert r["opp_v3_defence"] == r["opp_defenders_lost"] == 0.0


def test_thin_histories_are_not_scored() -> None:
    assert min(r["gw"] for r in study.replay(_league(), ["2023-24"])) == 5


def test_fit_recovers_a_planted_slope() -> None:
    rows = [
        {
            "season": "s",
            "fixture": i,
            "rate": 1.5,
            "x": i % 5 / 5,
            "y": 1.5 * math.exp(0.1 - i % 5 / 5),
        }
        for i in range(40)
    ]
    slope = study.fit(rows, ("x",), "y")
    assert slope["x"]["estimate"] == pytest.approx(-1.0)
    assert slope["intercept"]["estimate"] == pytest.approx(0.1)


def test_identical_arms_have_exactly_zero_gain() -> None:
    rows = [{"season": "s", "fixture": i, "rate": 1.4, "xg": 1.0, "goals": 1} for i in range(6)]
    arms = {"a": {"intercept": 0.1}, "b": {"intercept": 0.1}}
    for target in ("xg", "goals"):
        result = study.compare(rows, arms, "a", "b", target, 50)
        assert result["mean_gain"] == 0.0
        assert result["ci95"] == [0.0, 0.0]


@pytest.mark.parametrize(
    ("ci", "expected"),
    [((0.1, 0.2), "SUPPORTED"), ((-0.2, -0.1), "REFUTED"), ((-0.1, 0.2), "INCONCLUSIVE")],
)
def test_verdicts(ci: tuple[float, float], expected: str) -> None:
    assert study.verdict(ci) == expected


def test_a_second_evaluation_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    done = tmp_path / "result.json"
    done.write_text(json.dumps({}))
    monkeypatch.setattr(study, "RESULT", done)
    with pytest.raises(SystemExit):
        study.main(["evaluate", "--db", str(tmp_path / "none.duckdb")])


def test_notice_share_uses_played_matches_and_waits_for_four() -> None:
    league = _league()
    cutoff = {gw: (START + timedelta(days=7 * (gw - 1))).timestamp() for gw in range(1, 10)}
    # Week 6: the leading forward (0.5 xG of 0.05 * (5 + ... + 10)) is out for the first time.
    lost = study.notice_lost_share(league, "2023-24", 50, 10, cutoff[6])
    assert lost == pytest.approx(10 / 45)
    # Week 7: he is back, and his missed match leaves his own share unchanged.
    assert study.notice_lost_share(league, "2023-24", 60, 10, cutoff[7]) == 0.0
    assert study.notice_lost_share(league, "2023-24", 30, 10, cutoff[4]) is None


def test_notice_share_ignores_later_results() -> None:
    cutoff = (START + timedelta(days=35)).timestamp()
    shares = [
        [
            study.notice_lost_share(_league(tamper), "2023-24", fixture, team, cutoff)
            for fixture, team in ((50, 10), (50, 40), (51, 20), (51, 30))
        ]
        for tamper in (None, 7)
    ]
    assert shares[0] == shares[1]
