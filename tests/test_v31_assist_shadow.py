"""Synthetic observation and recipient transfer checks. No forecast fitting."""

import random
from dataclasses import replace

import pytest
from scripts.v31_assist_shadow import AssistObserver, adjust, factors, recipients

from fpl.models.player_engine_v3 import AttackDraw, GoalCredit, RosterPlayerTarget, ScoredPlayer
from tests.test_v31_lineup_integration import _eleven, _engine, _horizon
from tests.test_v31_minute_evidence import _MATCH


def test_draw_exposes_existing_rate_and_target_without_changing_simulation():
    seen = []

    def collect(match, index, events, players):
        for p in players:
            assert p.target.code == p.code and p.target.team_code == p.club
            assert p.target.position == p.position and p.assist_rate > 0
        seen.append(events)

    events = {}
    baseline = _horizon()
    assert baseline == _horizon(
        scoring_observer=collect, attack_evidence=events, minute_evidence={}
    )
    assert seen == events[10]


_PRIOR = {
    "by_position": {
        p: {"minutes": 900, "xa": 9, "assists": a}
        for p, a in [("GK", 100), ("FWD", 27), ("MID", 18), ("DEF", 9)]
    },
    "seasons": {"a": {}, "b": {}, "c": {}},
}


def test_shrink_once_and_separate_zero_xa_from_missing():
    opts = factors(_PRIOR)
    x = replace(_eleven(1)[-1], xa=0.0, minutes=90)
    y = replace(x, xa=1.0)
    assert adjust(x, "FWD", opts, "xa").xa == 0
    assert adjust(x, "FWD", opts, "minutes_prior").xa == pytest.approx(0.675)
    assert adjust(y, "FWD", opts, "xa").xa == pytest.approx(1.375)
    assert adjust(y, "FWD", opts, "minutes_prior").xa == pytest.approx(1.30)
    assert adjust(replace(x, xa=None), "FWD", opts, "minutes_prior").xa is None
    assert adjust(x, "MID", opts, "minutes_prior") == x
    assert adjust(replace(x, minutes=0), "FWD", opts, "minutes_prior").xa == 0
    assert adjust(replace(y, position="GK"), "GK", opts, "xa").xa == 1.0
    assert x.xa == 0.0 and y.xa == 1.0


def test_minimum_recipient_transfers_have_correct_probabilities():
    # P=(.5,.25,.25), Q=(.25,.5,.25): half of the first player's assists move to the second.
    for source, expected in [(1, 16), (2, 0), (3, 0)]:
        x = recipients(
            source, {1: 2.0, 2: 1.0, 3: 1.0}, {1: 1.0, 2: 2.0, 3: 1.0}, 32, random.Random(104)
        )
        assert len(x) == expected and all(c == 2 for c in x.values())
    assert not recipients(1, {1: 1.0}, {1: 10.0}, 32, random.Random(55))
    for weights in ({1: 0.0}, {1: float("nan")}, {2: 1.0}):
        with pytest.raises(ValueError, match="weight"):
            recipients(1, {1: 1.0}, weights, 32, random.Random(1))


def person(code, pos, club, bps, bonus, ga):
    t = RosterPlayerTarget(code, str(code), pos, club, 50)
    return ScoredPlayer(code, club, pos, 0, 90, 6, bps, 6 + bonus, bonus, ga, t, 1.0)


_PLAYERS = (
    person(11, "MID", 1, 40, 3, 1),
    person(12, "MID", 1, 35, 2, 1),
    person(13, "FWD", 1, 30, 1, 0),
    person(21, "DEF", 2, 30, 1, 0),
)
_GOAL = GoalCredit(60, False, 11, 12)


def test_moves_recompute_bonus_ties_and_return_events(monkeypatch):
    ob = AssistObserver(_engine([]), _PRIOR, seed=12, cap=33)
    monkeypatch.setattr(ob, "rates", lambda p: (1.0, (3.0 if p.code == 13 else 1.0), 1.0))
    ob(_MATCH, 0, AttackDraw((_GOAL,), ()), _PLAYERS)
    a = ob.changes["xa"]
    assert a[1, 12].assists == -16 and a[1, 13].assists == 16
    assert a[1, 12].bonus == -32 and a[1, 13].bonus == 16
    assert a[1, 12].points == -80 and a[1, 13].points == 64
    assert a[1, 12].returns == -16 and a[1, 13].assisted == 16
    assert not ob.changes["minutes_prior"]
    assert sum(x.assists for x in a.values()) == 0


def test_penalty_unassisted_substituted_and_self_assist(monkeypatch):
    ob = AssistObserver(_engine([]), _PRIOR, seed=12, cap=33)
    monkeypatch.setattr(ob, "rates", lambda p: (1.0, 9.0, 1.0) if p.code == 13 else (1.0, 1.0, 1.0))
    old = (*_PLAYERS[:2], replace(_PLAYERS[2], minutes=59), _PLAYERS[3])
    ob(_MATCH, 0, AttackDraw((_GOAL,), ()), old)
    ob(_MATCH, 1, AttackDraw((replace(_GOAL, penalty=True),), ()), _PLAYERS)
    ob(_MATCH, 2, AttackDraw((replace(_GOAL, assister=None),), ()), _PLAYERS)
    assert all(not arm for arm in ob.changes.values())
    with pytest.raises(ValueError, match="recipient"):
        ob(_MATCH, 3, AttackDraw((replace(_GOAL, assister=11),), ()), _PLAYERS)


def test_real_rate_computation_leaves_control_and_history_untouched():
    x = replace(_eleven(1)[-1], xa=0.0)
    engine = _engine([x])
    target = RosterPlayerTarget(x.code, "Example", "FWD", 1, 75)
    before = engine._prepare_club_roster([target])[0]
    p = replace(person(x.code, "FWD", 1, 10, 0, 0), target=target, assist_rate=before.r_ast_90)
    ob = AssistObserver(engine, _PRIOR, seed=12, cap=33)
    control, scaled, minutes = ob.rates(p)
    assert control == scaled == before.r_ast_90 and minutes > control
    assert engine._by_code[x.code][0] == x and engine._prepare_club_roster([target])[0] == before
    with pytest.raises(ValueError, match="control rate"):
        ob.rates(replace(p, assist_rate=123.0))


def test_concurrent_goals_keep_their_assist_counts_and_cap_single_return(monkeypatch):
    ob = AssistObserver(_engine([]), _PRIOR, seed=12, cap=33)

    # Both goals move in all 32 replicates from a two-assist player to an unused recipient.
    def move(source, old, new, n, rng):
        assert set(old) == set(new) == {12, 13}
        return dict.fromkeys(range(n), 13)

    monkeypatch.setattr("scripts.v31_assist_shadow.recipients", move)
    monkeypatch.setattr(ob, "rates", lambda p: (1.0, 1.0, 1.0))
    players = (
        replace(_PLAYERS[0], involvement=2),
        replace(_PLAYERS[1], involvement=2),
        *_PLAYERS[2:],
    )
    ob(_MATCH, 0, AttackDraw((_GOAL, _GOAL), ()), players)
    n = ob.n
    for a in ob.changes.values():
        assert a[1, 12].assists == -2 * n and a[1, 13].assists == 2 * n
        assert a[1, 12].returns == a[1, 12].assisted == a[1, 12].multi == -n
        assert a[1, 13].returns == a[1, 13].assisted == a[1, 13].multi == n
        assert all(sum(x.pmf.values()) == 0 for x in a.values())


def test_future_player_history_cannot_change_the_scenario():
    x = replace(_eleven(1)[-1], xa=0.25, kickoff_ts=10.0)
    engine = _engine([x])
    t = RosterPlayerTarget(x.code, "Player", "FWD", 1, 70)
    p = replace(
        person(x.code, "FWD", 1, 10, 0, 0),
        target=t,
        assist_rate=engine._prepare_club_roster([t])[0].r_ast_90,
    )
    ob = AssistObserver(engine, _PRIOR, seed=12, cap=33)
    assert ob.rates(p) == (p.assist_rate,) * 3
    engine._by_code[x.code] = [x]
    with pytest.raises(ValueError, match="cutoff"):
        AssistObserver(engine, _PRIOR, seed=12, cap=33).rates(p)
