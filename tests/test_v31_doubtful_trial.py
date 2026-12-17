"""Binding and protection for the doubtful-zero sensitivity arms."""

import pytest
from scripts.v31_doubtful_trial import METHODS, interventions, record_arm, verify_time

from fpl.models.player_engine_v3 import DoubtfulRole


def test_scenarios_restrict_roles_to_verified_players_and_supported_legs():
    meta = {
        "players": {
            "1": {"reason": "linked", "fixtures": [8]},
            "2": {"reason": "unconfirmed", "fixtures": []},
        }
    }
    eligible = {(16, 1): 1.0, (17, 1): 1.0, (18, 2): 1.0}
    roles = {(18, 2): (1, 2, 3)}
    arms = interventions(meta, eligible, roles)
    assert arms["role"] == roles
    assert not arms["inclusive"]
    for method in METHODS:
        assert arms[method] == {
            (16, 1): DoubtfulRole((8,), method),
            (17, 1): DoubtfulRole((8,), method),
        }
    meta["players"]["2"]["fixtures"] = [12]
    with pytest.raises(ValueError, match="evidence"):
        interventions(meta, eligible, roles)


@pytest.mark.parametrize("case", ["missing", "extra", "unavailable", "unexpected_role"])
def test_eligibility_and_evidence_must_match(case):
    meta = {"players": {"1": {"reason": "linked", "fixtures": [8]}}}
    roles = {}
    eligible = {(15, 1): 1.0}
    if case == "missing":
        meta["players"].clear()
    if case == "extra":
        meta["players"]["2"] = {"reason": "no", "fixtures": []}
    if case == "unavailable":
        eligible[15, 1] = 0.5
    if case == "unexpected_role":
        roles[19, 1] = (1, 2, 3)
    with pytest.raises(ValueError, match="evidence"):
        interventions(meta, eligible, roles)


def test_local_trial_cannot_be_backdated_or_recorded_after_deadline():
    stamps = {
        "as_of": "2026-12-16T01:00:00Z",
        "created_at": "2026-12-17T10:00:00Z",
        "deadline": "2026-12-19T11:00:00Z",
        "parent_created_at": "2026-12-17T09:00:00Z",
    }
    verify_time(stamps)
    for ts in ("2026-12-17T08:00:00Z", stamps["deadline"]):
        with pytest.raises(ValueError, match="deadline"):
            verify_time(dict(stamps, created_at=ts))


def test_storage_preserves_source_and_checks_both_archived_controls(monkeypatch):
    from scripts import v31_doubtful_trial as module

    def stub(result, *args):
        for k in ("legs", "fixtures", "weeks"):
            result[k][0]["variants"]["role"] = {"xp": 2.0}

    monkeypatch.setattr(module, "_record", stub)
    prior = {
        k: [{"variants": {"role": {"xp": 2.0}, "inclusive": {"xp": 1.0}}}]
        for k in ("legs", "weeks", "fixtures")
    }
    target = {k: [{"variants": {}}] for k in prior}
    record_arm(target, prior, "role", None, {}, None)
    assert target["legs"][0]["variants"] == {"role": {"xp": 2.0}}
    record_arm(target, prior, "weight", None, {}, None)
    assert "weight" not in prior["legs"][0]["variants"]
    with pytest.raises(ValueError, match="reproduce"):
        record_arm(target, prior, "inclusive", None, {}, None)


def test_in_memory_adapter_keeps_the_original_pool_and_restores_pmf_tuples():
    from scripts.v31_doubtful_trial import adapter
    from scripts.v31_minutes_review import POOL

    original = {"availability": 0}
    inclusive = {
        "availability": 1,
        "decision": {"pmf": [0.5, 0.5]},
        "conditional": {"pmf": [0.5, 0.5]},
    }
    prior = {"legs": [{"variants": {"original": original, "inclusive": inclusive}}]}
    restored = adapter(prior)["legs"][0]["variants"]
    assert restored[POOL]["availability"] == 0
    for key in ("decision", "conditional"):
        assert restored["inclusive"][key]["pmf"] == (0.5, 0.5)
        assert inclusive[key]["pmf"] == [0.5, 0.5]
    inclusive["conditional"] = None
    assert adapter(prior)["legs"][0]["variants"]["inclusive"]["conditional"] is None
