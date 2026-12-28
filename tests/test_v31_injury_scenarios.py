"""Synthetic original notices and later-week schedule perturbations."""

from copy import deepcopy

import pytest

from fpl.jobs import v31_availability_shadow as job
from fpl.validate.v3_fixture_availability import audit_availability
from tests.test_v3_fixture_availability import sample


def _case(status="i", chance=0, notice="Expected back 25 Aug", news="2026-08-12T12:00:00Z"):
    raw, bootstrap = sample(status, chance, notice, news_added=news)
    audit = audit_availability(raw, bootstrap, code=11)
    first, future = sorted(audit["rows"], key=lambda row: row["gw"])

    # Opening double, a blank and a later double. IDs run opposite to kickoff order.
    def leg(number, when, relation="after"):
        return dict(first["legs"][0], fixture=number, kickoff=when, date_relation=relation)

    later = dict(
        future,
        gw=3,
        schedule="scheduled",
        legs=[leg(30, "2026-09-04T12:00:00Z"), leg(40, "2026-09-01T12:00:00Z")],
    )
    # 23:30 UTC is the next UK calendar day in August.
    same_day = dict(
        future,
        gw=4,
        schedule="scheduled",
        legs=[leg(50, "2026-08-24T23:30:00Z", "on"), leg(60, "2026-08-25T23:30:00Z")],
    )
    audit["rows"] = [later, future, same_day, first]
    return audit, bootstrap


def test_injury_return_respects_uk_day_opening_week_blanks_and_chronology():
    audit, bootstrap = _case()
    original = deepcopy(audit)
    scenarios, report = job.injury_scenarios(audit, bootstrap, player="all")
    assert scenarios == {
        "if_fit_after_notice": {(60, 11): 1.0, (40, 11): 1.0, (30, 11): 1.0},
        "if_fit_one_later": {(40, 11): 1.0, (30, 11): 1.0},
    }
    assert report == {"11": "included"}
    assert job.injury_scenarios(audit, bootstrap, player=11)[0] == scenarios
    assert audit == original


def test_delay_does_not_invent_a_fixture_beyond_horizon():
    audit, bootstrap = _case()
    audit["rows"] = audit["rows"][1:]
    assert job.injury_scenarios(audit, bootstrap, player=11)[0] == {
        "if_fit_after_notice": {(60, 11): 1.0}
    }


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        ({"notice": "Expected back 12 Aug"}, "stale_notice"),
        ({"notice": "Expected back 25 Aug or later"}, "unverified_notice"),
        ({"news": None}, "unverified_notice"),
        ({"chance": 25}, "no_explicit_zero"),
    ],
)
def test_unresolved_injuries_are_explained_and_never_released(kwargs, reason):
    audit, bootstrap = _case(**kwargs)
    assert job.injury_scenarios(audit, bootstrap, player="all") == ({}, {"11": reason})
    with pytest.raises(ValueError, match=reason):
        job.injury_scenarios(audit, bootstrap, player=11)


@pytest.mark.parametrize("status", ["s", "n", "d"])
def test_non_injury_status_is_never_changed(status):
    audit, bootstrap = _case(status=status)
    assert job.injury_scenarios(audit, bootstrap, player="all") == ({}, {})
    with pytest.raises(ValueError, match="injured"):
        job.injury_scenarios(audit, bootstrap, player=11)


def test_bootstrap_identity_missing_schedule_and_cross_club_leaks_are_rejected():
    audit, bootstrap = _case()
    with pytest.raises(ValueError, match="bootstrap"):
        job.injury_scenarios(audit, bootstrap + b" ", player="all")
    for key, value in (("club_code", 666), ("schedule", "missing"), ("availability_status", "a")):
        broken = deepcopy(audit)
        broken["rows"][0][key] = value
        with pytest.raises(ValueError, match="injury"):
            job.injury_scenarios(broken, bootstrap, player="all")


@pytest.mark.parametrize("other", [{"evidence": b"{}"}, {"what_if_code": 12}])
def test_cannot_mix_injury_and_suspension_modes_before_reading_any_inputs(tmp_path, other):
    with pytest.raises(ValueError, match="mix"):
        job.run_availability(b"", tmp_path / "absent", injury_return="all", **other)
