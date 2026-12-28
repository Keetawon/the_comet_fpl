"""Synthetic same-day return evidence. Both archive readers run against checksummed inputs."""

import gzip
import hashlib
import io
import json
import tarfile
from collections.abc import Callable
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from tests.test_v31_injury_coverage import _capture

type Row = dict[str, Any]

_daily: Callable[..., Path] = _capture
_FIRST = "2026-08-09T23:00:00Z"  # Already 10 August in London.
_SECOND = "2026-08-12T14:00:00Z"


def _report() -> Row:
    return {
        "season": "2026-27",
        "gw_from": 16,
        "gw_to": 20,
        "as_of": "2026-08-02T02:00:00Z",
        "created_at": "2026-08-03T10:00:00Z",
        "deadline": "2026-08-04T12:00:00Z",
        "run_id": "x" * 64,
        "injury_screen": {"123": "included", "456": "stale_notice"},
        "weeks": [
            {"gw": gw, "code": 123, "team_code": 11, "audit": {"notice_date": "2026-08-10"}}
            for gw in (16, 17, 18, 19, 20)
        ],
        "fixtures": [
            {"fixture": f, "gw": g, "home_code": 11, "away_code": 22}
            for f, g in [(150, 16), (165, 17), (166, 17)]
        ],
        "legs": [
            {
                "code": code,
                "gw": gw,
                "fixture": f,
                "team_code": 11,
                "home": True,
                "audit": {"kickoff": when},
            }
            for code in (123, 456)
            for gw, f, when in [
                (16, 150, "2026-08-05T14:00:00Z"),
                (17, 166, _SECOND),
                (17, 165, _FIRST),
            ]
        ],
    }


def _review(root: Path, day: int = 17, report: Row | None = None) -> Row:
    from scripts.v31_return_followup import follow_up

    return follow_up(report or _report(), root, root, as_of=datetime(2026, 8, day, 12, tzinfo=UTC))


def _final(root: Path, *, checked: bool = True, minutes: int = 19, starts: int = 0) -> Path:
    folder = root / "gw-17"
    folder.mkdir()
    manifest = {
        "schema_version": "1",
        "mode": "player-history",
        "season": "2026-27",
        "history_through_gw": 17,
        "captured_at": "2026-08-14T06:00:00Z",
        "element_payloads": 1,
        "player_fixture_rows": 2,
    }
    (folder / "manifest.json").write_text(json.dumps(manifest))
    boot = {
        "teams": [{"id": 1, "code": 11}, {"id": 2, "code": 22}],
        "elements": [{"id": 5, "code": 123}],
        "events": [{"id": 17, "finished": True, "data_checked": checked}],
    }
    fixtures = [
        {"id": f, "event": 17, "team_h": 1, "team_a": 2, "finished": True, "kickoff_time": when}
        for f, when in ((165, _FIRST), (166, _SECOND))
    ]
    for name, data in (("bootstrap-static", boot), ("fixtures", fixtures)):
        (folder / f"{name}.json.gz").write_bytes(gzip.compress(json.dumps(data).encode()))
    legs = [
        {
            "element": 5,
            "fixture": f,
            "round": 17,
            "was_home": True,
            "opponent_team": 2,
            "kickoff_time": when,
            "minutes": m,
            "starts": s,
        }
        for f, when, m, s in ((165, _FIRST, minutes, starts), (166, _SECOND, 0, 0))
    ]
    with tarfile.open(folder / "element-summary.tar.gz", "w:gz") as archive:
        member = tarfile.TarInfo("./5.json")
        packed = json.dumps({"history": legs}).encode()
        member.size = len(packed)
        archive.addfile(member, io.BytesIO(packed))
    lines = [
        f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in folder.glob("*.gz")
    ]
    (folder / "SHA256SUMS").write_text("".join(lines))
    return folder


def _status(root: Path, **kwargs: Any) -> None:
    _daily(root, 3, 16, 4)
    _daily(root, 6, 17, 9, status="a", chance=100)
    _daily(root, 8, 17, 9, until="23 Aug", **kwargs)
    _daily(root, 9, 17, 9, hour="12", status="a", chance=100)  # Exactly deadline.
    _daily(root, 11, 18, 15)


def test_predeadline_and_unfinalized_legs_remain_pending(tmp_path: Path) -> None:
    _status(tmp_path)
    _final(tmp_path, checked=False)
    earlier = _review(tmp_path, 8)
    assert [r["fixture"] for r in earlier["rows"]] == [165, 166]
    for row in earlier["rows"]:
        assert row["status"] is None
        assert row["reason"] == "pending"
    for row in _review(tmp_path)["rows"]:
        assert row["reason"] == "pending"
        assert row["status"] == "i"
        assert row["minutes"] is None and row["started"] is None


def test_same_day_cameo_under_revised_notice_and_explicit_zero_in_double(tmp_path: Path) -> None:
    _status(tmp_path)
    _final(tmp_path)
    report = _report()
    original = deepcopy(report)
    observed = _review(tmp_path, report=report)
    assert report == original
    assert observed["run_id"] == report["run_id"]
    assert len(observed["daily"]["17"]["bootstrap_gzip_sha256"]) == 64
    assert len(observed["history"]["17"]["digest"]) == 64
    first, second = observed["rows"]
    assert first["code"] == 123 and first["reason"] == "observed"
    assert first["offset"] == 0 and first["band"] == "same_day"
    assert first["advisory_day"] == "2026-08-10"
    assert first["target_observed_at"] == "2026-08-08T10:00:00+00:00"
    assert first["status"] == "i" and first["chance"] == 0 and first["listed"] is False
    assert first["minutes"] == 19 and first["played"] and first["sub"] and not first["started"]
    assert second["minutes"] == 0 and not second["played"] and not second["sub"]
    assert "metrics" not in observed


def test_verified_fpl_status_can_precede_actual_minutes(tmp_path: Path) -> None:
    _status(tmp_path, status="a", chance=None)
    folder = _final(tmp_path, minutes=60, starts=1)
    pending = _review(tmp_path, 13)
    row = pending["rows"][0]
    assert row["listed"] is True and row["reason"] == "pending" and row["minutes"] is None
    resolved = _review(tmp_path)["rows"][0]
    assert resolved["started"] and resolved["sixty"] and not resolved["sub"]
    (folder / "element-summary.tar.gz").write_bytes(b"broken")
    assert _review(tmp_path, 13) == pending
    with pytest.raises(ValueError, match="checksum"):
        _review(tmp_path)


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"club": 2}, "changed_club"),
        ({"absent": True}, "missing_player"),
    ],
)
def test_identity_gaps_withhold_status_and_minutes(
    tmp_path: Path, change: Row, reason: str
) -> None:
    _status(tmp_path, **change)
    _final(tmp_path)
    row = _review(tmp_path)["rows"][0]
    assert row["reason"] == reason
    assert row["status"] is None and row["minutes"] is None


def test_no_rejoin_after_temporary_transfer_or_missed_deadline(tmp_path: Path) -> None:
    _daily(tmp_path, 3, 16, 4)
    _daily(tmp_path, 11, 18, 15)
    _daily(tmp_path, 17, 19, 21)
    report = _report()
    report["fixtures"].append({"gw": 18, "fixture": 171, "home_code": 11, "away_code": 22})
    report["legs"].append(
        {
            "gw": 18,
            "fixture": 171,
            "code": 123,
            "team_code": 11,
            "home": True,
            "audit": {"kickoff": "2026-08-15T14:00:00Z"},
        }
    )
    assert _review(tmp_path, report=report)["rows"][-1]["reason"] == "missing_gw"
    _daily(tmp_path, 8, 17, 9, club=2)
    assert _review(tmp_path, report=report)["rows"][-1]["reason"] == "changed_club"


@pytest.mark.parametrize("change", ["opponent", "kickoff", "venue"])
def test_terminal_schedule_must_still_match(tmp_path: Path, change: str) -> None:
    _status(tmp_path)
    _final(tmp_path)
    report = _report()
    leg = next(v for v in report["legs"] if v["code"] == 123 and v["fixture"] == 165)
    if change == "kickoff":
        leg["audit"]["kickoff"] = "2026-08-10T12:00:00Z"
    elif change == "opponent":
        report["fixtures"][1]["away_code"] = 33
    else:
        report["fixtures"][1].update(home_code=22, away_code=11)
        leg["home"] = False
    row = _review(tmp_path, report=report)["rows"][0]
    assert row["reason"] == "schedule_changed" and row["minutes"] is None
    assert row["status"] == "i"


@pytest.mark.parametrize(
    "created_at", ["2026-08-01T02:00:00Z", "2026-08-04T12:00:00Z", "2026-08-04T10:00:00Z"]
)
def test_replay_clock_must_be_predeadline_and_known(tmp_path: Path, created_at: str) -> None:
    report = _report()
    report["created_at"] = created_at
    with pytest.raises(ValueError, match="time"):
        _review(tmp_path, 3, report)


def test_post_origin_transfer_even_before_opening_deadline_breaks_continuity(
    tmp_path: Path,
) -> None:
    _daily(tmp_path, 3, 16, 4, club=2)
    _daily(tmp_path, 8, 17, 9)
    _daily(tmp_path, 11, 18, 15)
    _final(tmp_path)
    observed = _review(tmp_path)
    assert observed["counts"] == {"changed_club": 2}
    assert observed["rows"][0]["minutes"] is None


def test_terminal_history_without_deadline_cannot_confirm_continuity(tmp_path: Path) -> None:
    _daily(tmp_path, 3, 16, 4)
    _final(tmp_path)
    observed = _review(tmp_path)
    assert observed["counts"] == {"missing_gw": 2}
    assert observed["rows"][0]["minutes"] is None


def test_no_deadline_has_passed_yet(tmp_path: Path) -> None:
    _daily(tmp_path, 3, 16, 4)
    observed = _review(tmp_path, 3)
    assert observed["counts"] == {"pending": 2}
    assert not observed["daily"] and not observed["history"]


def test_conflicting_opening_deadline_stops_attachment(tmp_path: Path) -> None:
    _daily(tmp_path, 3, 16, 5)
    _daily(tmp_path, 8, 17, 9)
    with pytest.raises(ValueError, match="deadline"):
        _review(tmp_path)
