"""Exercise recovery estimates on entirely synthetic schedules, flags and outcomes."""

import gzip
import hashlib
import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from tests.test_v31_injury_coverage import _capture


def _at(day, hour=10):
    return datetime(2026, 8, day, hour, tzinfo=UTC)


def _day(root, day, gw, games=(), **kwargs):
    folder = _capture(root, day, gw, day + 1, **kwargs)
    schedule = [
        {
            "id": f,
            "event": g,
            "kickoff_time": _at(d, h).isoformat(),
            "team_h": 1,
            "team_a": 2,
            "finished": False,
        }
        for f, g, d, h in games
    ]
    manifest = folder / "manifest.json"
    manifest.write_text(json.dumps(dict(json.loads(manifest.read_bytes()), fixtures=len(games))))
    raw = gzip.compress(json.dumps(schedule).encode())
    (folder / "fixtures.json.gz").write_bytes(raw)
    with (folder / "SHA256SUMS").open("a") as file:
        file.write(f"{hashlib.sha256(raw).hexdigest()}  fixtures.json.gz\n")
    return folder


def _final(f, day, minutes, started, *, hour=14, captured=None):
    leg = SimpleNamespace(minutes=minutes, started=started, kickoff=_at(day, hour))
    return SimpleNamespace(
        digest="a" * 64,
        captured_at=captured or _at(day + 1),
        clubs={11: (f,), 22: (f,)},
        sides={f: (11, 22)},
        matches={(123, 11, f): leg},
    )


def _run(root, history, cutoff=29):
    from scripts.v31_recovery import follow_up

    return follow_up(root, history, as_of=_at(cutoff), through_gw=14)


def test_original_date_survives_revision_and_first_scheduled_leg_wins(tmp_path):
    _day(tmp_path, 3, 1, [(42, 3, 18, 14), (41, 3, 16, 14), (43, 4, 22, 14)], until="13 Aug")
    _day(tmp_path, 8, 2, [(43, 4, 22, 14)], until="21 Aug")
    _day(tmp_path, 14, 3, status="d", chance=75)
    _day(tmp_path, 20, 4, status="a", chance=None, stamp=None)
    _day(tmp_path, 25, 5)
    hist = {3: _final(41, 16, 23, False), 4: _final(43, 22, 65, True)}
    info, rows = _run(tmp_path, hist)
    assert info["anchors"] == 1
    assert info["duplicates"] == 1
    assert [(r["fixture"], r["offset"]) for r in rows] == [(41, 3), (43, 9)]
    first, second = rows
    assert first["sub"] and not first["started"] and not first["listed"]
    assert second["sixty"] and second["listed"] and second["started"]
    assert second["previous_minutes"] is None
    assert first["at_previous_minutes"] is None
    # Extending the archive beyond the cutoff, even with corrupt bytes, has no effect.
    late = _day(tmp_path, 30, 6)
    (late / "bootstrap-static.json.gz").write_bytes(b"unexpected")
    assert _run(tmp_path, hist) == (info, rows)


def test_unknown_targets_do_not_become_zero_or_get_replaced(tmp_path):
    _day(tmp_path, 3, 1, [(1, 2, 11, 14), (2, 3, 15, 14), (3, 4, 22, 14)], until="10 Aug")
    _day(tmp_path, 9, 2, club=2)
    _day(tmp_path, 13, 3, status="a", chance=100)
    _day(tmp_path, 20, 4, status="a", chance=100)
    _day(tmp_path, 24, 5)
    _, rows = _run(tmp_path, {3: _final(2, 15, 70, True), 4: _final(3, 22, 70, True)})
    assert [r["fixture"] for r in rows] == [1, 3]
    assert all(r["reason"] == "changed_club" and r["minutes"] is None for r in rows)
    assert all(r["listed"] is None for r in rows)


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"absent": True}, "missing_player"),
        (None, "missing_gw"),
        ({}, "schedule_changed"),
    ],
)
def test_match_censoring_and_status_have_distinct_denominators(tmp_path, change, reason):
    _day(tmp_path, 3, 1, [(2, 2, 12, 14)], until="10 Aug")
    if change is not None:
        _day(tmp_path, 9, 2, status="a", chance=None, stamp=None, **change)
    _day(tmp_path, 15, 3)
    _day(tmp_path, 20, 4)
    _, rows = _run(tmp_path, {2: _final(2, 13, 80, True)})
    assert rows[0]["reason"] == reason
    assert rows[0]["minutes"] is None
    assert rows[0]["listed"] is (True if change == {} else None)


def test_london_bands_blanks_no_lookahead_and_checked_sources(tmp_path):
    root = _day(
        tmp_path,
        3,
        1,
        [(3, 3, 15, 23), (4, 4, 23, 14), (5, 5, 31, 14), (6, 6, 31, 15)],
        until="16 Aug",
    )
    _day(tmp_path, 9, 2)
    _, rows = _run(tmp_path, {})
    assert [(r["band"], r["reason"]) for r in rows] == [
        ("same_day", "outside_window"),
        ("days_1_7", "outside_window"),
        ("days_15_plus", "outside_window"),
    ]
    (root / "fixtures.json.gz").write_bytes(b"invalid")
    with pytest.raises(ValueError, match="checksum"):
        _run(tmp_path, {})


def test_unchanged_id_and_kickoff_cannot_hide_a_venue_swap(tmp_path):
    _day(tmp_path, 3, 1, [(2, 2, 12, 14)], until="10 Aug")
    _day(tmp_path, 9, 2, status="a", chance=100, stamp=None)
    _day(tmp_path, 15, 3)
    history = _final(2, 12, 79, True)
    history.sides[2] = (22, 11)
    _, rows = _run(tmp_path, {2: history})
    assert rows[0]["reason"] == "schedule_changed"
    assert rows[0]["minutes"] is None


def test_reference_uses_only_pre_flag_information(tmp_path):
    hist = {}
    for gw, day, minutes in [(1, 2, 90), (2, 6, 67), (3, 10, 78)]:
        _day(tmp_path, day, gw, status="a", chance=None, stamp=None)
        hist[gw] = _final(gw, day + 1, minutes, True)
    _day(tmp_path, 15, 4, [(5, 5, 22, 14)], until="21 Aug", stamp="2026-08-14T12:00:00Z")
    _day(tmp_path, 20, 5, status="a", chance=100, stamp=None)
    _day(tmp_path, 25, 6)
    hist[5] = _final(5, 22, 73, True)
    _, rows = _run(tmp_path, hist)
    assert rows[0]["previous_minutes"] == 78
    assert rows[0]["at_previous_minutes"] is False
    hist[3].captured_at = _at(14, 13)
    assert _run(tmp_path, hist)[1][0]["previous_minutes"] is None
    hist[5].captured_at = _at(30)
    assert _run(tmp_path, hist)[1][0]["minutes"] is None


def test_flag_rates_and_playing_rates_are_distinct_with_no_imputation():
    from scripts.v31_recovery import rates

    rows = [
        {
            "code": i,
            "listed": flag,
            "minutes": m,
            "started": s,
            "sub": sub,
            "sixty": sixty,
            "at_previous_minutes": None,
        }
        for i, flag, m, s, sub, sixty in [
            (1, True, 0, False, False, False),
            (2, False, 12, False, True, False),
            (3, None, 90, True, False, True),
            (4, True, None, None, None, None),
        ]
    ]
    values = rates(rows)
    assert values["listed"]["n"] == 3
    assert values["listed"]["rate"] == pytest.approx(2 / 3)
    assert values["listed"]["low"] < 2 / 3 < values["listed"]["high"]
    assert values["played"]["rate"] == pytest.approx(2 / 3)
    assert values["started"]["n"] == 3
    assert values["played_when_listed"]["n"] == 1
    assert values["played_when_listed"]["rate"] == 0
    assert values["played_while_flagged"] == 1
    assert values["at_previous_minutes"]["rate"] is None
    assert rates([])["sixty"]["low"] is None
    assert rates(rows, exclude_code=1)["played_when_listed"]["rate"] is None
