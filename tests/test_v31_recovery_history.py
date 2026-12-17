"""Build miniature history packages with real tar members and checksums."""

import gzip
import hashlib
import io
import json
import tarfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from scripts.v31_recovery_history import History, load_history

_CAPTURE = datetime(2026, 9, 9, tzinfo=UTC)
_KICKOFF = "2026-09-05T15:00:00Z"


@pytest.fixture
def sample() -> dict[str, Any]:
    return {
        "manifest": {
            "schema_version": "1",
            "season": "2026-27",
            "mode": "player-history",
            "history_through_gw": 2,
            "captured_at": _CAPTURE.isoformat(),
            "element_payloads": 1,
            "player_fixture_rows": 3,
        },
        "boot": {
            "teams": [{"id": n, "code": n * 10} for n in (1, 2, 3, 4)],
            "events": [{"id": 2, "finished": True, "data_checked": True}],
            # Player has since transferred to club 40.
            "elements": [{"id": 5, "team": 4, "code": 501}],
        },
        "fixtures": [
            {"id": 7, "event": 1, "team_h": 2, "team_a": 1, "kickoff_time": "2026-08-28T14:00:00Z"},
            {"id": 9, "event": 2, "team_h": 1, "team_a": 3, "kickoff_time": "2026-09-06T14:00:00Z"},
            {"id": 8, "event": 2, "team_h": 2, "team_a": 1, "kickoff_time": _KICKOFF},
        ],
        "legs": [
            {
                "fixture": 7,
                "round": 1,
                "was_home": False,
                "opponent_team": 2,
                "minutes": 12,
                "starts": 0,
            },
            {
                "fixture": 8,
                "round": 2,
                "was_home": False,
                "opponent_team": 2,
                "minutes": 60,
                "starts": 1,
            },
            {
                "fixture": 9,
                "round": 2,
                "was_home": True,
                "opponent_team": 3,
                "minutes": 0,
                "starts": 0,
            },
        ],
    }


def _pack(root: Path, sample: dict[str, Any], names: tuple[str, ...] = ("./5.json",)) -> Path:
    dest = root / "gw-2"
    dest.mkdir(exist_ok=True)
    (dest / "manifest.json").write_text(json.dumps(sample["manifest"]))
    for fixture in sample["fixtures"]:
        fixture.setdefault("finished", True)
    for key, name in (("boot", "bootstrap-static"), ("fixtures", "fixtures")):
        raw = json.dumps(sample[key]).encode()
        (dest / f"{name}.json.gz").write_bytes(gzip.compress(raw))
    legs = sample["legs"]
    for leg, fx in zip(legs, [0, 2, 1], strict=True):
        leg.setdefault("element", 5)
        leg.setdefault("kickoff_time", sample["fixtures"][fx]["kickoff_time"])
    with tarfile.open(dest / "element-summary.tar.gz", "w:gz") as tar:
        payload = json.dumps({"history": legs}).encode()
        for name in names:
            item = tarfile.TarInfo(name)
            item.size = len(payload)
            tar.addfile(item, io.BytesIO(payload))
    lines = [f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in dest.glob("*.gz")]
    (dest / "SHA256SUMS").write_text("".join(lines))
    return dest


def _read(root: Path, as_of: datetime = _CAPTURE) -> dict[int, History]:
    return load_history(root, through_gw=2, as_of=as_of)


def test_exact_week_matches_club_at_kickoff_and_preserves_blank_and_double(
    tmp_path: Path, sample: dict[str, Any]
) -> None:
    folder = _pack(tmp_path, sample)
    weeks = _read(tmp_path)
    assert set(weeks) == {2}
    week = weeks[2]
    assert week.captured_at == _CAPTURE
    assert week.clubs == {10: (8, 9), 20: (8,), 30: (9,), 40: ()}
    assert week.sides == {8: (20, 10), 9: (10, 30)}
    assert set(week.matches) == {(501, 10, 8), (501, 10, 9)}
    start, missed = week.matches[501, 10, 8], week.matches[501, 10, 9]
    assert (start.minutes, start.started, start.kickoff) == (
        60,
        True,
        datetime.fromisoformat(_KICKOFF),
    )
    assert (missed.minutes, missed.started) == (0, False)
    assert len(week.digest) == 64
    with (folder / "manifest.json").open("a") as stream:
        stream.write("\n")
    assert _read(tmp_path)[2].digest != week.digest


def test_cutoff_before_capture_ignores_unreadable_future_payload(
    tmp_path: Path, sample: dict[str, Any]
) -> None:
    folder = _pack(tmp_path, sample)
    (folder / "element-summary.tar.gz").write_bytes(b"damaged")
    assert not _read(tmp_path, _CAPTURE - timedelta(microseconds=1))
    assert not load_history(tmp_path, through_gw=1, as_of=_CAPTURE)
    with pytest.raises(ValueError, match="checksum"):
        _read(tmp_path)
    with pytest.raises(ValueError, match="aware"):
        _read(tmp_path, datetime(2026, 9, 9))


def test_substitute_is_distinct_from_no_appearance(tmp_path: Path, sample: dict[str, Any]) -> None:
    sample["legs"][1].update(minutes=14, starts=0)
    _pack(tmp_path, sample)
    match = _read(tmp_path)[2].matches[501, 10, 8]
    assert (match.minutes, match.started) == (14, False)


@pytest.mark.parametrize("flag", ["finished", "data_checked", "fixture"])
def test_unready_packages_give_no_labels(tmp_path: Path, sample: dict[str, Any], flag: str) -> None:
    if flag == "fixture":
        sample["fixtures"][1]["finished"] = False
    else:
        sample["boot"]["events"][0][flag] = False
    _pack(tmp_path, sample)
    assert _read(tmp_path) == {}


@pytest.mark.parametrize(
    ("field", "invalid"),
    [
        ("starts", 2),
        ("starts", True),
        ("minutes", 91),
        ("minutes", -1),
        ("minutes", None),
        ("minutes", "60"),
        ("opponent_team", 3),
        ("was_home", True),
        ("kickoff_time", "2026-09-05T16:00:00Z"),
        ("fixture", 7),
        ("round", 1),
        ("element", 9),
    ],
)
def test_invalid_or_misidentified_history_fails_closed(
    tmp_path: Path, sample: dict[str, Any], field: str, invalid: object
) -> None:
    sample["legs"][1][field] = invalid
    _pack(tmp_path, sample)
    with pytest.raises(ValueError, match=r"validation error|fixture|kickoff"):
        _read(tmp_path)


@pytest.mark.parametrize("names", [("../5.json",), ("5.json", "./5.json"), ("6.json",)])
def test_archive_members_must_map_uniquely_to_registry(
    tmp_path: Path, sample: dict[str, Any], names: tuple[str, ...]
) -> None:
    _pack(tmp_path, sample, names)
    with pytest.raises(ValueError, match="member"):
        _read(tmp_path)


@pytest.mark.parametrize(
    "fault",
    ["season", "counts", "duplicate", "club", "fixture", "time", "event", "checksum", "overlap"],
)
def test_reject_ambiguous_or_inconsistent_proof(
    tmp_path: Path, sample: dict[str, Any], fault: str
) -> None:
    if fault == "season":
        sample["manifest"]["season"] = "2025-26"
    if fault == "counts":
        sample["manifest"]["player_fixture_rows"] = 2
    if fault == "duplicate":
        sample["legs"][2] = sample["legs"][1]
    if fault == "club":
        sample["boot"]["teams"][0]["code"] = 20
    if fault == "fixture":
        sample["fixtures"].append(sample["fixtures"][1])
    if fault == "time":
        sample["fixtures"][2]["kickoff_time"] = _CAPTURE.isoformat()
    if fault == "overlap":
        sample["fixtures"][1]["kickoff_time"] = _KICKOFF
    if fault == "event":
        sample["boot"]["events"].append(sample["boot"]["events"][0])
    folder = _pack(tmp_path, sample)
    if fault == "checksum":
        sums = folder / "SHA256SUMS"
        sums.write_bytes(sums.read_bytes() * 2)
    with pytest.raises(
        ValueError, match=r"validation error|rows|fixture|registry|event|checksum|simultaneous"
    ):
        _read(tmp_path)
