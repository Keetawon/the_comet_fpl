"""Synthetic league results. All measures are the attacking side's observations."""

from dataclasses import replace
from typing import Any

import pytest

from fpl.publish.v31_matchup_profiles import Side, tier_labels, validate_profiles, venue_profiles

CLUBS = range(1, 21)
XG = "expected_goals"


def game(
    f: int, home: int, away: int, xg: float | None = None, gf: int = 0, ga: int = 0
) -> list[Side]:
    return [
        Side(f, 1, home, away, True, gf, ga, {XG: xg}),
        Side(f, 1, away, home, False, ga, gf, {}),
    ]


def league() -> list[Side]:
    sides = []
    for club in CLUBS:
        place = {8: 7, 14: 13}.get(club, club)
        for shift in range(3):
            sides.extend(
                game(3 * club + shift, club, (club + shift) % 20 + 1, gf=21 - place, ga=place)
            )
    return sides


def test_average_ranks() -> None:
    sides = league()
    profiles = venue_profiles(CLUBS, sides, {})
    validate_profiles(profiles)
    labels = tier_labels(CLUBS, sides)
    for unit in ("attack", "defence"):
        for club, rank in [(7, 7.5), (8, 7.5), (13, 13.5), (14, 13.5)]:
            assert profiles[club]["home"][unit]["rank"] == rank
            assert labels[club, True, unit] == "normal"
        assert labels[1, True, unit] == "strong"
        assert labels[20, True, unit] == "weak"
        assert profiles[1]["home"][unit]["groups"]["unclassified"] == 3


def test_three_games_required_at_each_venue_separately() -> None:
    sides = league()[:-2] + game(100, 4, 3)
    labels = tier_labels(CLUBS, sides)
    assert len(labels) == 40 and all(not home for _, home, _ in labels)
    p = venue_profiles(CLUBS, sides, {})
    assert p[1]["home"]["attack"]["rank"] is None
    assert p[1]["home"]["attack"]["tier"] is None
    validate_profiles(p)


def test_penalty_and_own_goal_after_red_card() -> None:
    # Only shot was a penalty. The own goal adds to the score but creates no shot.
    home, away = game(1, 1, 2, gf=2)
    sides = [
        replace(home, measures={XG: 0.79, "shots_inside_box": 1}),
        replace(away, measures={XG: 0}),
    ]
    sides += game(2, 1, 3, 0.0) + game(3, 1, 4)
    historical = {
        (1, 2, False, "defence"): "weak",
        (1, 2, False, "attack"): "strong",
        (1, 1, True, "attack"): "normal",
        (3, 4, False, "defence"): "weak",
    }
    p = venue_profiles(CLUBS, sides, historical)
    validate_profiles(p)
    attack = p[1]["home"]["attack"]
    defence = p[2]["away"]["defence"]
    assert attack["goals"] == defence["goals"] == 2
    assert attack["groups"] == {"weak": 2, "normal": 0, "strong": 0, "unclassified": 1}
    assert defence["groups"]["normal"] == 1
    assert defence["measures"][XG]["mean"] == 0.79
    assert defence["measures"][XG]["peer_gap"] == 0.79
    assert defence["measures"]["shots_inside_box"]["mean"] == 1
    assert defence["measures"]["shots_outside_box"]["mean"] is None
    assert p[1]["home"]["defence"]["measures"][XG]["by_tier"]["strong"] == {
        "mean": 0,
        "measured": 1,
    }
    m = attack["measures"][XG]
    assert m["measured"] == 2 and m["mean"] == 0.395
    assert m["by_tier"]["weak"] == {"mean": 0.79, "measured": 1}
    assert m["paired"] == m["references"] == 0 and m["peer_gap"] is None
    empty = p[20]["away"]["attack"]
    assert empty["games"] == 0 and empty["measures"][XG]["mean"] is None


def test_peer_mean_is_match_weighted() -> None:
    sides = game(1, 1, 2, 4) + game(2, 1, 3, 1)
    for i in range(4, 9):
        sides += game(i, i, 2, 1)
    sides += game(9, 4, 3, 2) + game(10, 5, 3) + game(11, 2, 1, 10)
    p = venue_profiles(CLUBS, sides, {})
    validate_profiles(p)
    m = p[1]["home"]["attack"]["measures"][XG]
    assert m["paired"] == 2
    assert m["references"] == 6
    assert m["peer_gap"] == 1
    assert p[1]["away"]["defence"]["measures"][XG]["mean"] == 10


@pytest.mark.parametrize(
    "change",
    [
        {"club": 21},
        {"home": True},
        {"gw": 2},
        {"opponent": 3},
        {"goals": 1},
        {"conceded": -1},
        {"measures": {XG: float("inf")}},
        {"measures": {XG: float("nan")}},
        {"measures": {XG: -1}},
        {"measures": {"shots_inside_box": 0.5}},
        {"measures": {XG: True}},
        {"measures": {"other": 0}},
    ],
)
def test_invalid_side(change: dict[str, Any]) -> None:
    a, b = game(1, 1, 2)
    with pytest.raises(ValueError, match=r"fixture|measure|count"):
        tier_labels(CLUBS, [a, replace(b, **change)])


def test_ambiguous_identity() -> None:
    sides = game(1, 1, 2)
    for invalid in (
        sides[:1],
        sides * 2,
        sides + game(1, 3, 4),
        sides + game(2, 1, 2),
        game(1, 1, 1),
    ):
        with pytest.raises(ValueError, match="fixture"):
            venue_profiles(CLUBS, invalid, {})
    with pytest.raises(ValueError, match="twenty"):
        tier_labels([*range(1, 20), 1], [])
    with pytest.raises(ValueError, match="historical"):
        venue_profiles(CLUBS, sides, {(1, 2, True, "attack"): "weak"})


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("rank", 2),
        ("tier", "weak"),
        ("groups.weak", 1),
        ("goals", 61),
        ("games", 4),
        ("extra", 1),
        ("measures.expected_goals.mean", 0),
        ("measures.expected_goals.measured", True),
        ("measures.expected_goals.by_tier.weak.measured", 1),
        ("measures.expected_goals.references", 1),
        ("measures.expected_goals.peer_gap", 0),
    ],
)
def test_reject_inconsistent_profiles(path: str, value: Any) -> None:
    profiles = venue_profiles(CLUBS, league(), {})
    target = profiles[1]["home"]["attack"]
    *prefix, key = path.split(".")
    for part in prefix:
        target = target[part]
    target[key] = value
    with pytest.raises(ValueError, match=r"rank|venue|support|count"):
        validate_profiles(profiles)


def test_equal_rates_with_different_games_and_inclusive_boundaries() -> None:
    # Give club 7 the same rate as 6 over four games, breaking the previous 7/8 tie.
    sides = league() + game(100, 7, 20, gf=18, ga=3) + game(101, 14, 20, gf=4, ga=17)
    p = venue_profiles(CLUBS, sides, {})
    for unit in ("attack", "defence"):
        assert p[7]["home"][unit]["rank"] == 6.5
        assert p[7]["home"][unit]["tier"] == "strong"
        assert p[14]["home"][unit]["rank"] == 14
        assert p[14]["home"][unit]["tier"] == "weak"
    validate_profiles(p)


@pytest.mark.parametrize(
    ("field", "value", "error"),
    [("references", 2, "counts"), ("mean", 1.1, "measurements"), ("peer_gap", 0.5, "differences")],
)
def test_league_reconciliation(field: str, value: float, error: str) -> None:
    p = venue_profiles(CLUBS, game(1, 1, 3, 1) + game(2, 2, 3, 2), {})
    m = p[1]["home"]["attack"]["measures"][XG]
    m[field] = value
    with pytest.raises(ValueError, match=error):
        validate_profiles(p)


def test_away_attack_matches_home_defence_with_distinct_reference_games() -> None:
    # Away 2 created 3 at 1 and 1 at 3. Away 4 created 2 at 1.
    sides = []
    for f, home, away, value in [(1, 1, 2, 3), (2, 3, 2, 1), (3, 1, 4, 2)]:
        a, b = game(f, home, away, 9)
        sides.extend([a, replace(b, measures={XG: value})])
    p = venue_profiles(
        CLUBS, sides, {(1, 1, True, "defence"): "weak", (1, 2, False, "attack"): "strong"}
    )
    defence = p[1]["home"]["defence"]["measures"][XG]
    attack = p[2]["away"]["attack"]["measures"][XG]
    assert attack["by_tier"]["weak"] == defence["by_tier"]["strong"] == {"mean": 3, "measured": 1}
    assert attack["paired"] == defence["paired"] == 1
    assert attack["references"] == defence["references"] == 1
    assert defence["peer_gap"] == 2
    assert attack["peer_gap"] == 1
    validate_profiles(p)


@pytest.mark.parametrize("additional", [False, True])
def test_reject_redistributed_references(additional: bool) -> None:
    sides = game(1, 1, 4, 1) + game(2, 2, 4, 1) + game(3, 3, 4, 1)
    if additional:
        # Club 1 cannot use its own two away observations as a smaller reference pool.
        sides += game(4, 5, 1, 1) + game(5, 6, 1, 1)
    profiles = venue_profiles(CLUBS, sides, {})
    validate_profiles(profiles)
    metrics = [profiles[c]["home"]["attack"]["measures"][XG] for c in CLUBS]
    assert [m["references"] for m in metrics[:3]] == [2, 2, 2]
    metrics[0]["references"] -= 1
    metrics[4 if additional else 1]["references"] += 1
    with pytest.raises(ValueError, match="reference counts"):
        validate_profiles(profiles)
