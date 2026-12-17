"""Descriptive own-goal tables and independently reconciled archive totals."""

import pytest
from scripts.v31_own_goal_review import historical, rankings, read_result

_GAME = b"""id,finished,stats
1,True,"[{'identifier':'assists','h':[{'element':1,'value':1}],'a':[]}]"
"""
_PLAYERS = b"""id,element_type,assists,expected_assists
1,4,1,0.11
2,3,0,0.23
"""


def test_archive_keeps_original_position_and_denominators():
    r = historical(_GAME, _PLAYERS)
    assert r["assists"] == r["league_assists"] == 1
    assert r["league_xa"] == pytest.approx(0.34) and r["xa"] == pytest.approx(0.11)
    with pytest.raises(ValueError, match="assists"):
        historical(_GAME, _PLAYERS.replace(b"4,1", b"4,0"))
    with pytest.raises(ValueError, match="missing"):
        historical(_GAME, _PLAYERS.replace(b"0.23", b""))


def test_ranks_are_position_scoped_and_computed_at_full_precision():
    players = [
        {"position": p, "code": i, "control": a, "credit": a, "full": b}
        for p, i, a, b in [("MID", 1, 1.0, 0.997), ("MID", 2, 1.0, 0.998), ("GK", 3, 3.0, 2.9)]
    ]
    rankings(players)
    assert [x["control_rank"] for x in players] == [1, 2, 1]
    assert [x["full_rank"] for x in players] == [2, 1, 1]


def test_reject_modified_trial(tmp_path):
    p = tmp_path / "fake.json"
    p.write_text('{"trial_sha256":"fake"}')
    with pytest.raises(ValueError, match="digest"):
        read_result(p)
