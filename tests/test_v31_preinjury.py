"""Offline evidence selection. History package integrity has its own tar-level tests."""

import gzip
import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from scripts.v31_recovery_history import History, Match


def _at(day: int) -> datetime:
    return datetime(2026, 8, day, 10, tzinfo=UTC)


def _source(
    gw: int,
    *,
    club: int = 1,
    status: str = "i",
    news: int | None = 19,
    day: int = 30,
    absent: bool = False,
    chance: int | None = 0,
) -> dict[str, Any]:
    player = {
        "team": club,
        "code": 123,
        "status": status,
        "element_type": 3,
        "chance_of_playing_next_round": chance,
        "news": f"Expected back {day} Aug",
        "news_added": _at(news).isoformat() if news else None,
    }
    return {
        "teams": [{"id": 1, "code": 11}, {"id": 2, "code": 22}],
        "events": [
            {"id": gw, "is_next": True, "deadline_time": _at(min(31, gw * 5 + 1)).isoformat()}
        ],
        "elements": [] if absent else [player],
    }


def _add(root: Path, stamp: int, gw: int, **kwargs: Any) -> Path:
    source = _source(gw, **kwargs)
    folder = root / _at(stamp).date().isoformat() / _at(stamp).strftime("%Y-%m-%dT%H%M%SZ")
    folder.mkdir(parents=True)
    manifest = {
        "schema_version": "1",
        "captured_at": _at(stamp).isoformat(),
        "season": "2026-27",
        "teams": 2,
        "events": 1,
        "elements": len(source["elements"]),
    }
    (folder / "manifest.json").write_text(json.dumps(manifest))
    raw = gzip.compress(json.dumps(source).encode())
    (folder / "bootstrap-static.json.gz").write_bytes(raw)
    (folder / "SHA256SUMS").write_text(
        f"{hashlib.sha256(raw).hexdigest()}  bootstrap-static.json.gz\n"
    )
    return folder


@pytest.fixture
def weeks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[int, History]:
    from scripts import v31_preinjury as model

    history = {}
    for gw, minutes, start in [(1, 0, False), (2, 65, False), (3, 12, True)]:
        _add(tmp_path, gw * 5, gw, status="a", news=None, chance=None)
        leg = Match(minutes, start, _at(gw * 5 + 1))
        history[gw] = History(
            _at(gw * 5 + 2), "b" * 64, {11: (gw,)}, {(123, 11, gw): leg}, {gw: (11, 22)}
        )
    _add(tmp_path, 20, 4, status="d", chance=50, news=18, day=22)
    _add(tmp_path, 23, 5, news=19, day=25)
    monkeypatch.setattr(model, "load_history", lambda *a, **kw: history)
    return history


def _evidence(root: Path, **kwargs: Any) -> dict[str, Any]:
    from scripts.v31_preinjury import evidence

    return evidence(
        root, root, as_of=_at(25), bootstrap=json.dumps(_source(5, **kwargs)).encode(), codes={123}
    )


def _check_missing(root: Path, reason: str, **kwargs: Any) -> None:
    p = _evidence(root, **kwargs)["players"]["123"]
    assert p["reason"] == reason
    assert all(p[k] is None for k in ("starts", "start_flags", "minutes", "fixtures"))


def test_original_doubtful_timestamp_kept_across_revisions_and_roles_are_observed(
    tmp_path: Path, weeks: dict[int, History]
) -> None:
    data = _evidence(tmp_path)
    p = data["players"]["123"]
    assert p["reason"] == "supported"
    assert p["club_code"] == 11
    assert p["flag_gw"] == 4
    assert p["boundary"] == _at(18).isoformat()
    assert p["fixtures"] == [1, 2, 3]
    assert p["minutes"] == [0, 65, 12]
    assert p["start_flags"] == [0, 0, 1]
    assert p["starts"] == 1
    assert data["source_gap_seconds"] == 2 * 86400
    assert data["history"]["3"]["digest"] == weeks[3].digest
    assert data["daily"][-1]["captured_at"] == _at(23).isoformat()
    future = _add(tmp_path, 27, 6, news=26)
    (future / "bootstrap-static.json.gz").write_bytes(b"damaged")
    assert _evidence(tmp_path) == data


@pytest.mark.parametrize("day", [18, 19, 24])
def test_injury_boundary_is_strict(tmp_path: Path, weeks: dict[int, History], day: int) -> None:
    weeks[3] = replace(weeks[3], captured_at=_at(day))
    _check_missing(tmp_path, "late_history")


@pytest.mark.parametrize(
    ("fault", "reason"),
    [
        ("missing", "missing_history"),
        ("blank", "not_single_fixture"),
        ("double", "not_single_fixture"),
        ("identity", "missing_leg"),
        ("zero_start", "invalid_leg"),
        ("too_early", "invalid_leg"),
    ],
)
def test_unresolved_or_impossible_record_cannot_be_a_non_start(
    tmp_path: Path, weeks: dict[int, History], fault: str, reason: str
) -> None:
    h = weeks[1]
    if fault == "missing":
        weeks.pop(1)
    elif fault in ("blank", "double"):
        h.clubs[11] = () if fault == "blank" else (1, 10)
    elif fault == "identity":
        h.matches.clear()
    else:
        h.matches[123, 11, 1] = Match(
            0, fault == "zero_start", _at(5 if fault == "too_early" else 6)
        )
    _check_missing(tmp_path, reason)


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"club": 2}, "changed_club"),
        ({"absent": True}, "missing_player"),
        ({"status": "a", "chance": 100, "news": None}, "unverified_spell"),
    ],
)
def test_gaps_and_breaks_in_archived_spell(
    tmp_path: Path, weeks: dict[int, History], change: dict[str, Any], reason: str
) -> None:
    _add(tmp_path, 22, 5, **change)
    _check_missing(tmp_path, reason)


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"club": 2}, "changed_club"),
        ({"absent": True}, "missing_player"),
        ({"news": 22}, "unverified_news_gap"),
        ({"news": None}, "unverified_notice"),
        ({"day": 24}, "unverified_notice"),
        ({"status": "d"}, "unverified_notice"),
        ({"chance": None}, "unverified_notice"),
    ],
)
def test_bootstrap_must_match_archive_identity_and_fresh_notice(
    tmp_path: Path, weeks: dict[int, History], change: dict[str, Any], reason: str
) -> None:
    _check_missing(tmp_path, reason, **change)


def test_zero_starts_remain_eligible_evidence(tmp_path: Path, weeks: dict[int, History]) -> None:
    weeks[3].matches[123, 11, 3] = Match(0, False, _at(16))
    p = _evidence(tmp_path)["players"]["123"]
    assert p["reason"] == "supported"
    assert p["starts"] == 0


def test_no_crossing_skipped_gameweeks(tmp_path: Path, weeks: dict[int, History]) -> None:
    from scripts.v31_preinjury import evidence

    data = evidence(
        tmp_path, tmp_path, as_of=_at(29), bootstrap=json.dumps(_source(7)).encode(), codes={123}
    )
    assert data["players"]["123"]["reason"] == "missing_gw"


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        ({"club": 2}, "changed_club"),
        ({"absent": True}, "missing_player"),
    ],
)
def test_intermittent_registry_change_in_prior_window(
    tmp_path: Path, weeks: dict[int, History], kwargs: dict[str, Any], reason: str
) -> None:
    _add(tmp_path, 9, 2, status="a", chance=100, news=None, **kwargs)
    _check_missing(tmp_path, reason)


def test_current_deadline_cannot_contradict_archive(
    tmp_path: Path, weeks: dict[int, History]
) -> None:
    from scripts.v31_preinjury import evidence

    data = _source(5)
    data["events"][0]["deadline_time"] = _at(27).isoformat()
    with pytest.raises(ValueError, match="deadline"):
        evidence(
            tmp_path, tmp_path, as_of=_at(25), bootstrap=json.dumps(data).encode(), codes={123}
        )


def test_input_guards(tmp_path: Path, weeks: dict[int, History]) -> None:
    from scripts.v31_preinjury import evidence

    with pytest.raises(ValueError, match="timestamp"):
        _evidence(tmp_path, news=26)
    with pytest.raises(ValueError, match=r"season|timezone"):
        evidence(tmp_path, tmp_path, as_of=datetime(2026, 8, 25), bootstrap=b"", codes={123})
    source = _source(5)
    source["elements"] *= 2
    with pytest.raises(ValueError, match="bootstrap"):
        evidence(
            tmp_path, tmp_path, as_of=_at(25), bootstrap=json.dumps(source).encode(), codes={123}
        )
    (tmp_path / "2026-08-20" / "2026-08-20T100000Z" / "bootstrap-static.json.gz").write_bytes(b"x")
    with pytest.raises(ValueError, match="checksum"):
        _evidence(tmp_path)
