"""Only synthetic suspensions and explicit sensitivity assumptions."""

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from fpl.artifacts.prospective_points import (
    artifact_bytes,
    build_artifact_rows,
    read_artifact_bytes,
)
from fpl.validate.v3_fixture_availability import audit_availability
from fpl.validate.v31_suspension_scenarios import suspension_scenarios
from tests.test_fixture_grain_transport import _fixture_inputs, _players
from tests.test_v3_fixture_availability import proof, sample, version

_NEWS = "2026-08-12T12:00:00Z"


def test_explicit_what_if_uses_kickoffs_across_weeks_and_ignores_advisory_dates():
    # Add a GW2 game rescheduled between the original double's two games.
    f, b = sample(news="Suspended until 20 Sep")
    original = read_artifact_bytes(f)
    extra = {"fixture": 3, "gw": 2, "kickoff_time": datetime(2026, 8, 24, 12, tzinfo=UTC)}
    p, q = _players()
    p = replace(p, availability_status="s", availability_multiplier=0, chance_of_playing=0)
    inputs = _fixture_inputs()
    forecast = artifact_bytes(
        replace(
            original,
            manifest=original.manifest.model_copy(
                update={
                    "fixture_count": 3,
                    "team_fixture_row_count": 6,
                    "player_fixture_row_count": 4,
                }
            ),
            team_fixture_rows=original.team_fixture_rows
            + tuple(s.model_copy(update=extra) for s in original.team_fixture_rows[:2]),
            player_fixture_rows=(
                *original.player_fixture_rows,
                original.player_fixture_rows[0].model_copy(update=extra),
            ),
            rows=build_artifact_rows(
                season="2026-27",
                gw_from=1,
                gw_to=2,
                players=(p, q),
                fixtures=(*inputs, replace(inputs[0], **extra)),
            ),
        )
    )
    audit = audit_availability(forecast, b)
    assert suspension_scenarios(audit, b) == {}
    assert suspension_scenarios(audit, b, what_if_code=11) == {
        "if_fit_after_1": {(3, 11): 1.0, (2, 11): 1.0},
        "if_fit_after_2": {(2, 11): 1.0},
    }
    # A proof for the original two legs would skip the intervening fixture.
    assert (
        suspension_scenarios(audit_availability(forecast, b, proof(forecast, version())), b) == {}
    )


@pytest.mark.parametrize("reason", ["red_card", "yellow_cards"])
def test_conditional_clearance_for_second_leg_only(reason):
    f, b = sample(news_added=_NEWS)
    audit = audit_availability(f, b, proof(f, version(reason=reason)))
    assert suspension_scenarios(audit, b) == {"if_fit_on_attested_legs": {(2, 11): 1.0}}
    with pytest.raises(ValueError, match="mix"):
        suspension_scenarios(audit, b, what_if_code=11)
    assert audit["rows"][0]["availability_multiplier"] == 0


@pytest.mark.parametrize(("status", "chance"), [("i", 0), ("n", 0), ("s", 25), ("d", 0)])
def test_no_injury_parent_club_or_nonzero_overrides(status, chance):
    f, b = sample(status, chance, news_added=_NEWS)
    with pytest.raises(ValueError, match="suspended"):
        suspension_scenarios(audit_availability(f, b), b, what_if_code=11)
    assert suspension_scenarios(audit_availability(f, b, proof(f, version())), b) == {}


def test_source_identity_and_direct_player_selection():
    f, b = sample()
    audit = audit_availability(f, b)
    assert suspension_scenarios(audit, b, what_if_code=11) == {"if_fit_after_1": {(2, 11): 1.0}}
    with pytest.raises(ValueError, match="bootstrap"):
        suspension_scenarios(audit, b + b" ", what_if_code=11)
    with pytest.raises(ValueError, match="suspended"):
        suspension_scenarios(audit, b, what_if_code=99)


@pytest.mark.parametrize(
    "changes",
    [
        {"known_at": "2026-08-12T11:59:59Z"},
        {"known_at": "2026-08-21T17:30:01Z"},
        {"reason": "other"},
        {"withdrawn": True},
        {"club_code": 106},
        {"intervening_schedule_verified": False},
        {"decisions": version()["decisions"][:1]},
    ],
)
def test_incomplete_late_superseded_or_unsupported_proof(changes):
    f, b = sample(news_added=_NEWS)
    assert suspension_scenarios(audit_availability(f, b, proof(f, version(**changes))), b) == {}


@pytest.mark.parametrize("first", [0, 2])
def test_current_audit_can_accept_but_selector_vetoes_immediate_or_unexplained_clearance(first):
    f, b = sample(news_added=_NEWS, news="Suspended until 22 Aug")
    v = version()
    v["decisions"][0].update(remaining_before=first, decision="suspended" if first else "eligible")
    audit = audit_availability(f, b, proof(f, v))
    assert audit["rows"][0]["requires_new_simulation"]
    assert suspension_scenarios(audit, b) == {}


@pytest.mark.parametrize(
    ("news", "added"),
    [("Suspended until 26 Aug", _NEWS), ("Suspended until 25 Aug", None), ("", _NEWS)],
)
def test_missing_or_conflicting_advisory_notice_vetoes_attested_clearance(news, added):
    f, b = sample(news=news, news_added=added)
    assert suspension_scenarios(audit_availability(f, b, proof(f, version())), b) == {}
