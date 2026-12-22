from dataclasses import replace
from itertools import product
from pathlib import Path

import pytest

from fpl.models.football_engine_v3 import match_prediction_from_incumbent_pmfs
from fpl.models.player_engine_v3 import (
    MinuteEvidence,
    PlayerEngineV3,
    PlayerHistoryObs,
    RosterPlayerTarget,
)
from fpl.validate.v3_role_change_start_v1 import (
    Club,
    Fit,
    RoleStartEngine,
    design,
    fit_coefficients,
    normalized_starts,
    reserve_claim,
    role_flags,
    starter,
)

SEASON = "2023-24"
CUTOFF = 1000.0
TARGET = RosterPlayerTarget(1, "Example", "MID", 101, 60)


def history(minutes: list[int]) -> list[PlayerHistoryObs]:
    return [
        PlayerHistoryObs(
            season=SEASON,
            season_idx=2,
            gw=i + 1,
            fixture=100 + i,
            kickoff_ts=10.0 * i,
            code=1,
            position="MID",
            team_code=101,
            opponent_code=102,
            was_home=True,
            minutes=m,
            starts=int(m >= 60),
            goals=0,
            est_pen_goals=0,
            pen_attempts=0,
            assists=0,
            clean_sheets=0,
            goals_conceded=0,
            saves=0,
            penalties_saved=0,
            penalties_missed=0,
            own_goals=0,
            yellow_cards=0,
            red_cards=0,
            bps=0,
            bonus=0,
            npxg=None,
            xa=None,
            threat=None,
            creativity=None,
            influence=None,
            cbi=None,
            tackles=None,
            recoveries=None,
            value=60,
        )
        for i, m in enumerate(minutes)
    ]


@pytest.mark.parametrize(
    ("minutes", "expected"),
    [
        ([0, 0, 0, 59, 60], (1, 0, 0, 0, 0, 0)),
        ([0, 0, 0, 60, 60], (0, 1, 0, 0, 0, 0)),
        ([60, 0, 59, 60, 60], (0, 1, 0, 0, 0, 0)),
        ([60, 60, 59, 60, 60], (0, 0, 0, 0, 0, 0)),
        ([60, 59, 60, 0, 1], (0, 0, 1, 0, 0, 0)),
        ([60, 60, 0, 0, 59], (0, 0, 1, 0, 0, 0)),
        ([60, 59, 59, 0, 59], (0, 0, 0, 0, 0, 0)),
        ([60, 59, 60, 0, 0], (0, 0, 0, 1, 0, 0)),
        ([60, 59, 59, 0, 0], (0, 0, 0, 0, 0, 0)),
        ([60, 60, 60, 60, 60], (0, 0, 0, 0, 1, 0)),
        ([0, 0, 0, 0, 0], (0, 0, 0, 0, 0, 1)),
    ],
)
def test_pattern_boundaries(minutes, expected):
    assert role_flags(history(minutes), TARGET, SEASON, CUTOFF) == expected


def test_history_orders_double_and_filters_transfer_future_and_prior_season():
    rows = history([70, 0, 0, 0, 60, 60])
    rows[-1] = replace(rows[-1], gw=rows[-2].gw)
    noise = [
        replace(rows[-1], fixture=1, minutes=0, team_code=102),
        replace(rows[-1], fixture=2, minutes=0, season="2022-23"),
        replace(rows[-1], fixture=3, minutes=0, kickoff_ts=CUTOFF),
        replace(rows[-1], fixture=4, minutes=0, kickoff_ts=CUTOFF + 1),
        replace(rows[-1], fixture=5, minutes=0, code=2),
    ]
    expected = (0, 1, 0, 0, 0, 0)
    assert role_flags([*noise, *reversed(rows)], TARGET, SEASON, CUTOFF) == expected
    assert role_flags(rows, TARGET, SEASON, CUTOFF) == expected
    assert role_flags(rows, TARGET, SEASON, rows[4].kickoff_ts) is None
    assert role_flags(rows, replace(TARGET, team_code=102), SEASON, CUTOFF) is None
    assert role_flags(rows, replace(TARGET, position="GK"), SEASON, CUTOFF) is None


def test_calibration_and_roles_are_deterministic_and_penalize_only_indicators():
    config = Fit(
        feature_l2=1.0, logit_input_floor=1e-6, max_steps=60, max_gradient=1e-7, max_halvings=30
    )
    rows = []
    for p, bits in product((0.2, 0.35, 0.6, 0.8), product((0, 1), repeat=4)):
        x = design(p, (*bits, 0, 0), config.logit_input_floor)
        n = int(20 * p) + 2 * bits[0]
        rows.extend([(x, True)] * n + [(x, False)] * (20 - n))
    cal = fit_coefficients(rows, 2, config)
    assert len(cal) == 2
    model = fit_coefficients(rows, 5, config)
    assert model == fit_coefficients(rows, 5, config)
    assert model[2] > 0
    stronger = fit_coefficients(rows, 5, replace_fit(config, 10.0))
    assert 0 < stronger[2] < model[2]
    assert cal == fit_coefficients(rows, 2, replace_fit(config, 10.0))


def replace_fit(fit: Fit, l2: float) -> Fit:
    return fit.model_copy(update={"feature_l2": l2})


def test_normalization_only_changes_raw_eligible_inputs_and_matches_seeded_engine():
    engine = PlayerEngineV3()
    pos = ("GK", "GK", *(["DEF"] * 5), *(["MID"] * 6), *(["FWD"] * 4))
    members = {
        t: [RosterPlayerTarget(t * 100 + i, str(i), p, t, 60) for i, p in enumerate(pos)]
        for t in (1, 2)
    }
    base = {t: engine._prepare_club_roster(r) for t, r in members.items()}
    starters = {t: tuple(starter(s) for s in states) for t, states in base.items()}
    clubs = {
        t: Club(t, starters[t], {t * 100 + 4: (1, 0, 0, 0, 0, 0)}, normalized_starts(starters[t]))
        for t in starters
    }
    beta = (0.0, 1.0, 1.0, 0.0, 0.0)
    candidate = RoleStartEngine(engine, clubs, beta, 1e-6)
    for team, r in members.items():
        adjusted = candidate._prepare_club_roster(r)
        for before, after in zip(base[team], adjusted, strict=True):
            if before.target.code in clubs[team].flags:
                assert after.raw_healthy_start > before.raw_healthy_start
                assert replace(after, raw_healthy_start=before.raw_healthy_start) == before
            else:
                assert before == after
        p = clubs[team].after(beta, 1e-6)
        assert sum(p[t.code] for t in r if t.position == "GK") == pytest.approx(1, abs=0.001)
        assert sum(p[t.code] for t in r if t.position != "GK") == pytest.approx(10, abs=0.001)
        assert p[team * 100] == clubs[team].control[team * 100]
    match = match_prediction_from_incumbent_pmfs(
        season=SEASON,
        gw=12,
        fixture=100,
        home_code=1,
        away_code=2,
        home_pmf=(0.6, 0.4),
        away_pmf=(0.5, 0.5),
    )
    args = {
        "match_pred": match,
        "home_roster": members[1],
        "away_roster": members[2],
        "seed": 202627,
        "draws": 2000,
    }
    evidence: dict[int, MinuteEvidence] = {}
    control = engine.simulate_fixture(**args, minute_evidence=evidence)
    identity = RoleStartEngine(engine, clubs, (), 1e-6)
    assert control == identity.simulate_fixture(**args)
    for club in clubs.values():
        for code, p in club.control.items():
            assert evidence[code].starts / 2000 == pytest.approx(p, abs=0.05)
            assert evidence[code].available_trials == 2000
    assert candidate.simulate_fixture(**args) == candidate.simulate_fixture(**args)


def test_claim_is_exclusive_and_preserves_interrupted_run(tmp_path: Path):
    path = tmp_path / "claims" / "role.json"
    reserve_claim(path, {"commit": "preregistered"})
    first = path.read_bytes()
    with pytest.raises(ValueError, match="already claimed"):
        reserve_claim(path, {"commit": "other"})
    assert path.read_bytes() == first
