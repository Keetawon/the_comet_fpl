from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from fpl.artifacts.v3_score_evidence import ScoreEvidence
from fpl.models.football_engine_v3 import FootballEngineV3, V3Hyperparameters
from fpl.models.v31_matchup import MatchupHistory, contrast
from fpl.storage.v31_matchup_facts import MatchSide

CUT = datetime(2026, 12, 16, tzinfo=UTC)


def history(*, strong: bool = False, counters: bool = False) -> list[MatchSide]:
    # Each of 20 clubs meets every other team, alternating venues.
    rows = []
    for a in range(1, 21):
        for b in range(a + 1, 21):
            fixture = 100 * a + b
            for t, o in ((a, b), (b, a)):
                home = ((a + b) % 2 == 0) == (t == a)
                pos = 50 + (10 if t <= 7 else 0) - (10 if o <= 7 else 0)
                extra = (
                    40
                    if ((strong and home and t == 20) or (counters and t == 20 and o <= 7))
                    else 0
                )
                rows.append(
                    MatchSide(
                        "2026-27",
                        fixture,
                        CUT - timedelta(days=fixture),
                        t,
                        o,
                        home,
                        1,
                        pos,
                        (25 if home else 15) + extra,
                        4,
                        0 if t % 2 else None,
                        "a" * 64,
                    )
                )
    return rows


def build(rows):
    return MatchupHistory(rows, season="2026-27", cutoff=CUT, prior=5.5)


def test_no_new_signal_from_uniform_league_home_advantage():
    data = build(history())
    effect = data.effect(20, 2, True)
    assert effect.venue_ratio == pytest.approx(1)
    assert effect.matchup_ratio == pytest.approx(1)
    assert data.profile(20).fastbreak_count == 0
    assert data.profile(20).fastbreak_total is None
    assert data.profile(1).fastbreak_count == 5
    assert data.profile(1).fastbreak_total == 0
    assert data.profile(1).attack == "normal"  # tied midrank, no code tiebreak


def test_club_home_advantage_is_centered_and_shrunk():
    data = build(history(strong=True))
    assert data.effect(20, 2, True).venue_ratio > 1
    assert data.effect(20, 2, False).venue_ratio < 1
    result = contrast([1.0, 1.0, 1.0, 0.0, 0.0, 0.0], [True] * 3 + [False] * 3, 5.5)
    assert result.value == pytest.approx(0.5 * 3 / 8.5)
    assert contrast([1.0] * 5, [True] * 2 + [False] * 3, 5.5).value == 0


def test_possession_style_effect_is_evidence_driven_and_venue_specific():
    data = build(history(counters=True))
    high = data.effect(20, 2, False)
    assert data.profile(2).style == "high"
    assert high.matchup_ratio > high.venue_ratio
    assert high.attacking.style.matches == 7
    low = data.effect(20, 18, False)
    assert low.matchup_ratio < low.venue_ratio


def test_profile_excludes_compared_fixture_and_invalid_evidence_rejected():
    rows = history()
    changed = [replace(r, xg=99) if r.fixture == 120 else r for r in rows]
    assert build(changed).profile(1, exclude=120) == build(rows).profile(1, exclude=120)
    for bad in (
        rows[:-1],
        [*rows, rows[-1]],
        [replace(rows[0], kickoff=CUT), *rows[1:]],
        [replace(rows[0], season="2025-26"), *rows[1:]],
    ):
        with pytest.raises(ValueError, match=r"two sides|history crosses"):
            build(bad)
    assert build([]).effect(20, 2, True).matchup_ratio == 1
    # Unclassifiable opposition never pads the comparator group.
    blank = build(history()[:4]).effect(1, 2, True).attacking
    assert blank.strength.other_games == blank.style.other_games == 0
    mask = [True] * 3 + [False] * 3 + [None]
    assert contrast([1.0, 1.0, 1.0, 0.0, 0.0, 0.0, 55.0], mask, 5.5).value == pytest.approx(
        0.5 * 3 / 8.5
    )


def test_pressure_only_moves_nonpenalty_channel_and_opposing_pressure():
    config = V3Hyperparameters()
    engine = FootballEngineV3(config)
    kw = {"season": "2026-27", "gw": 16, "fixture": 155, "home_code": 1, "away_code": 2}
    old = engine.predict_fixture(**kw)
    assert engine.predict_fixture(**kw, pressure_ratios=(1.0, 1.0)) == old
    new = engine.predict_fixture(**kw, pressure_ratios=(1.5, 1.0))
    ScoreEvidence.from_prediction(new, **kw)
    assert new.lambda_home > old.lambda_home
    assert new.cs_away < old.cs_away
    assert new.pen_share_home < old.pen_share_home
    assert new.pen_share_away == old.pen_share_away
    assert new.opp_pressure_home == old.opp_pressure_home
    assert new.opp_pressure_away == old.opp_pressure_away * 1.5
    assert sum(new.home_pmf[3:]) > sum(old.home_pmf[3:])
    for invalid in (0, -1, float("nan"), float("inf")):
        with pytest.raises(ValueError, match="pressure ratios"):
            engine.predict_fixture(**kw, pressure_ratios=(invalid, 1.0))


def test_strong_attack_against_weak_defence_requires_extra_pressure():
    # Rank by chance quality. The rank alone must not increase pressure.
    def rows(extra):
        return [
            replace(
                r,
                xg=1 + (r.team_code <= 7) + (r.opponent_code >= 14),
                possession=50,
                box_touches=r.box_touches
                + (extra if r.team_code == 1 and r.opponent_code >= 14 else 0),
            )
            for r in history()
        ]

    flat = build(rows(0))
    assert flat.profile(1).attack == "strong"
    assert flat.profile(20).defence == "weak"
    assert flat.effect(1, 20, True).matchup_ratio == pytest.approx(1)
    data = build(rows(45))
    effect = data.effect(1, 20, True)
    assert effect.attacking.strength.matches == 7
    assert effect.attacking.strength.value > 0
    assert effect.matchup_ratio > effect.venue_ratio
    assert data.effect(1, 2, True).attacking.strength.value < 0


def test_counter_counts_are_descriptive_only():
    rows = history(counters=True)
    first = build(rows)
    second = build([replace(r, fastbreak_shots=3) for r in rows])
    assert first.profile(20).fastbreak_total is None
    assert second.profile(20).fastbreak_total == 15
    assert first.effect(20, 2, False) == second.effect(20, 2, False)
