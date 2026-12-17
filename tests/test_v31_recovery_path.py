"""Synthetic flags and final fixture histories for descriptive return paths."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from scripts.v31_injury_coverage import Row, _Capture, _Player
from scripts.v31_recovery_history import History, Match


def _day(gw: int) -> datetime:
    return datetime(2026, 8, 1, tzinfo=UTC) + timedelta(weeks=gw)


def _weeks(statuses: str, minutes: list[int]) -> tuple[list[_Capture], dict[int, History]]:
    caps = []
    history = {}
    for gw, (s, m) in enumerate(zip(statuses, minutes, strict=True), 1):
        stamp = _day(gw)
        flag = s in ("i", "d")
        person = _Player.model_validate(
            {
                "team": 1,
                "code": 123,
                "status": s,
                "element_type": 3,
                "chance_of_playing_next_round": (75 if s == "d" else 0) if flag else None,
                "news": "Knock - 75% chance of playing" if flag else "",
                "news_added": (stamp - timedelta(hours=1)).isoformat() if flag else None,
            },
            strict=True,
        )
        cap = _Capture(
            stamp,
            gw,
            stamp + timedelta(hours=4),
            "1" * 64,
            {123: (11, person)},
            {1: 11, 2: 22},
            Path("."),
        )
        caps.append(cap)
        fx = gw + 100
        leg = Match(m, m >= 60, stamp + timedelta(days=1))
        history[gw] = History(
            stamp + timedelta(days=2),
            "2" * 64,
            {11: (fx,), 22: (fx,)},
            {(123, 11, fx): leg},
            {fx: (11, 22)},
        )
    return caps, history


def _study(
    monkeypatch: pytest.MonkeyPatch, caps: list[_Capture], history: dict[int, History]
) -> tuple[Row, list[Row]]:
    from scripts import v31_recovery_path as model

    monkeypatch.setattr(model, "_captures", lambda *a: (caps, {c.gw: c for c in caps}))
    monkeypatch.setattr(model, "load_history", lambda *a, **k: history)
    return model.study(Path("."), Path("."))


def test_one_first_path_per_player_fixed_three_includes_following_zeroes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caps, history = _weeks("aaadidiiia", [70, 0, 90, 0, 0, 21, 0, 68, 0, 82])
    history[8].matches[123, 11, 108] = replace(history[8].matches[123, 11, 108], started=False)
    meta, rows = _study(monkeypatch, caps, history)
    assert len(rows) == 1
    r = rows[0]
    assert (r["code"], r["club_code"], r["origin_gw"], r["origin_fixture"]) == (123, 11, 4, 104)
    assert r["missed"] == 2
    assert r["missed_flags"] == "d|i"
    assert r["duration"] == "2-3"
    assert not r["left_censored"]
    assert r["prior_starts"] == 2
    assert r["reason"] == "complete"
    assert r["game1_fixture"] == 106
    assert r["game1_status"] == "d"
    assert r["game2_minutes"] == 0
    group = meta["duration"]["2-3"]
    assert group["first"] == group["matched"][0]
    assert group["first"]["sub"] == 1
    assert group["matched"][1]["played"] == 0
    assert group["matched"][2]["sixty"] == 1
    assert group["matched"][2]["starts"] == 0
    assert meta["preceded_by_play"]["all"]["players"] == 1
    assert meta["duration"]["4+"]["first"]["mean_minutes"] is None
    assert all(not isinstance(value, (list, dict, tuple)) for value in r.values())


@pytest.mark.parametrize(
    "label", ["Knock", "Concussion", "Hamstring injury - Expected back 15 Dec"]
)
def test_left_censoring_blanks_and_partial_followup(
    monkeypatch: pytest.MonkeyPatch, label: str
) -> None:
    caps, history = _weeks("iidiiia", [0, 0, 0, 0, 0, 0, 26])
    caps[0].roster[123][1].news = label
    history[3] = replace(history[3], clubs={11: (), 22: ()}, matches={}, sides={})
    meta, rows = _study(monkeypatch, caps, history)
    r = rows[0]
    assert r["missed"] == 5
    assert r["duration"] == "4+"
    assert r["left_censored"]
    assert r["reason"] == "outside_window"
    assert r["game1_minutes"] == 26
    assert r["game2_minutes"] is None
    assert r["prior_starts"] is None
    assert meta["preceded_by_play"]["all"]["players"] == 0
    group = meta["duration"]["4+"]
    assert group["incomplete_after_return"] == 1
    assert group["first"]["n"] == 1
    assert all(m["n"] == 0 for m in group["matched"])


@pytest.mark.parametrize(
    "news",
    [
        "Suspended until 15 Aug",
        "parent club injury",
        "Illness",
        "Lack of match fitness",
        "",
        None,
        "Knee injury - Suspended",
    ],
)
def test_only_explicit_injury_news_enters(
    monkeypatch: pytest.MonkeyPatch, news: str | None
) -> None:
    caps, history = _weeks("dia", [0, 0, 70])
    caps[0].roster[123][1].news = news
    caps[1].roster[123][1].news_added = None
    meta, rows = _study(monkeypatch, caps, history)
    assert not rows
    assert meta["duration"]["all"]["players"] == 0


@pytest.mark.parametrize(
    "reason",
    [
        "missing_player",
        "missing_gw",
        "missing_history",
        "changed_club",
        "double",
        "missing_leg",
        "unknown_club",
        "invalid_leg",
        "unflagged_zero",
        "unverified_flag",
    ],
)
def test_never_resume_after_censoring(monkeypatch: pytest.MonkeyPatch, reason: str) -> None:
    caps, history = _weeks("adiiia", [82, 0, 0, 0, 0, 88])
    if reason == "missing_player":
        caps[2].roster.clear()
    if reason == "missing_gw":
        del caps[2]
    if reason == "missing_history":
        del history[3]
    if reason == "changed_club":
        caps[2].roster[123] = (22, caps[2].roster[123][1])
    if reason == "double":
        history[3].clubs[11] = (103, 999)
    if reason == "missing_leg":
        history[3].matches.clear()
    if reason == "unknown_club":
        del history[3].clubs[11]
    if reason == "invalid_leg":
        history[3].matches[123, 11, 103] = replace(history[3].matches[123, 11, 103], started=True)
    if reason == "unflagged_zero":
        caps[2].roster[123][1].status = "a"
    if reason == "unverified_flag":
        caps[2].roster[123][1].news = "Illness"
    meta, rows = _study(monkeypatch, caps, history)
    assert len(rows) == 1
    assert rows[0]["reason"] == reason
    assert rows[0]["missed"] == 1
    assert rows[0]["game1_minutes"] is None
    assert meta["duration"]["1"]["unreturned"] == 1


def test_initial_timestamp_and_gap_are_strict(monkeypatch: pytest.MonkeyPatch) -> None:
    caps, history = _weeks("aaadiaaa", [60, 88, 77, 0, 0, 26, 12, 70])
    history[3] = replace(history[3], captured_at=_day(4) - timedelta(hours=1))
    _, rows = _study(monkeypatch, caps, history)
    assert rows[0]["prior_starts"] is None
    assert rows[0]["role_reason"] == "late_history"
    gap = replace(
        caps[4],
        stamp=caps[4].stamp - timedelta(hours=3),
        roster={123: (22, caps[4].roster[123][1])},
    )
    caps.insert(4, gap)
    _, rows = _study(monkeypatch, caps, history)
    assert rows[0]["reason"] == "changed_club"


def test_late_return_cannot_change_first_three_or_extend_cutoff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caps, history = _weeks("a" * 12 + "iia", [85] * 12 + [0, 0, 70])
    meta, rows = _study(monkeypatch, caps, history)
    assert rows[0]["reason"] == "outside_window"
    assert rows[0]["game1_minutes"] is None
    assert meta["duration"]["all"]["unreturned"] == 1
