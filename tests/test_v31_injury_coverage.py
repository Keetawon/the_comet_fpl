"""Synthetic daily packages only. No scores or event-live payloads required."""

import csv
import gzip
import hashlib
import json

import pytest


def _capture(
    root,
    day,
    gw,
    deadline,
    *,
    until="23 Aug",
    club=1,
    stamp="2026-08-01T12:00:00Z",
    status="i",
    chance=0,
    hour="10",
    absent=False,
):
    ts = f"2026-08-{day:02d}T{hour}:00:00Z"
    folder = root / ts[:10] / ts.replace(":", "")
    folder.mkdir(parents=True)
    player = {
        "code": 123,
        "team": club,
        "status": status,
        "chance_of_playing_next_round": chance,
        "news_added": stamp,
        "news": f"Expected back {until}",
        "element_type": 3,
    }
    roster = [] if absent else [player]
    manifest = {
        "schema_version": "1",
        "season": "2026-27",
        "captured_at": ts,
        "elements": len(roster),
        "events": 1,
        "teams": 2,
    }
    data = {
        "events": [
            {"id": gw, "is_next": True, "deadline_time": f"2026-08-{deadline:02d}T12:00:00Z"}
        ],
        "teams": [{"id": 1, "code": 11}, {"id": 2, "code": 22}],
        "elements": roster,
    }
    payload = gzip.compress(json.dumps(data).encode())
    digest = hashlib.sha256(payload).hexdigest()
    (folder / "manifest.json").write_text(json.dumps(manifest))
    (folder / "bootstrap-static.json.gz").write_bytes(payload)
    (folder / "SHA256SUMS").write_text(f"{digest}  bootstrap-static.json.gz\n")
    return folder


def test_preserve_revisions_at_capture_time_without_recounting_repeated_deadlines(tmp_path):
    from scripts.v31_injury_coverage import audit

    _capture(tmp_path, 4, 1, 6, until="12 Aug")
    _capture(tmp_path, 5, 1, 6)
    _capture(tmp_path, 11, 2, 12)
    _capture(tmp_path, 16, 3, 17, until="21 Aug")
    _capture(tmp_path, 24, 4, 25, status="a", chance=None, stamp=None)
    _capture(tmp_path, 27, 5, 28)
    summary, rows = audit(tmp_path)
    assert summary["selected_gws"] == [1, 2, 3, 4]
    assert summary["fresh_dated_rows"] == 3
    assert summary["unique_players"] == 1
    assert summary["notice_timestamps"] == 1
    assert summary["timestamps_with_revisions"] == 1
    assert summary["notice_versions"] == 2
    assert summary["versions_with_post_date_coverage"] == 2
    assert [(r["gw"], r["advisory_day"], r["first_for_version"]) for r in rows] == [
        (1, "2026-08-23", True),
        (2, "2026-08-23", False),
        (3, "2026-08-21", True),
    ]
    assert rows[2]["captured_at"] == "2026-08-16T10:00:00+00:00"
    assert rows[0]["next_1"] == "on_or_before"
    assert rows[0]["next_3"] == "after"
    assert rows[0]["next_4"] == "outside_window"


@pytest.mark.parametrize(
    ("change", "reason"),
    [({"absent": True}, "missing_player"), ({"club": 2}, "changed_club"), ({}, "on_or_before")],
)
def test_missing_targets_or_transfers_are_not_treated_as_recovery(tmp_path, change, reason):
    from scripts.v31_injury_coverage import audit

    _capture(tmp_path, 8, 1, 9, until="23 Aug")
    _capture(tmp_path, 22, 3, 24, status="a", chance=None, stamp=None, **change)
    _capture(tmp_path, 26, 4, 28)
    summary, rows = audit(tmp_path)
    assert rows[0]["next_1"] == "missing_gw"
    assert rows[0]["next_2"] == reason
    assert summary["versions_with_post_date_coverage"] == 0


@pytest.mark.parametrize(
    "change",
    [
        {"until": "03 Aug"},
        {"until": "31 Feb"},
        {"status": "s"},
        {"status": "d"},
        {"chance": None},
        {"chance": 25},
        {"stamp": None},
    ],
)
def test_only_fresh_dated_zero_injuries_enter_coverage(tmp_path, change):
    from scripts.v31_injury_coverage import audit

    _capture(tmp_path, 8, 1, 9, **change)
    _capture(tmp_path, 23, 2, 24)
    assert audit(tmp_path)[1] == []


def test_same_day_uses_london_and_target_roster_only(tmp_path):
    from scripts.v31_injury_coverage import audit

    _capture(tmp_path, 7, 1, 9, until="23 Aug")
    _capture(tmp_path, 23, 2, 24, status="d", chance=75, hour="23")
    _capture(tmp_path, 25, 3, 27)
    assert audit(tmp_path)[1][0]["next_1"] == "after"


def test_change_of_club_prevents_merging_notices_with_reused_timestamp(tmp_path):
    from scripts.v31_injury_coverage import audit

    _capture(tmp_path, 3, 1, 5)
    _capture(tmp_path, 7, 2, 9, club=2)
    _capture(tmp_path, 10, 3, 15)
    summary, rows = audit(tmp_path)
    assert summary["notice_timestamps"] == 2
    assert all(r["first_for_version"] for r in rows)
    assert rows[0]["next_1"] == "changed_club"


@pytest.mark.parametrize("bad", ["blank_status", "duplicate_club", "duplicate_player"])
def test_inconsistent_roster_cannot_supply_coverage(tmp_path, bad):
    from scripts.v31_injury_coverage import audit

    _capture(tmp_path, 3, 1, 5)
    folder = _capture(tmp_path, 7, 2, 9)
    payload = folder / "bootstrap-static.json.gz"
    data = json.loads(gzip.decompress(payload.read_bytes()))
    if bad == "blank_status":
        data["elements"][0]["status"] = " "
    elif bad == "duplicate_club":
        data["teams"].append({"id": 3, "code": 11})
    else:
        data["elements"].append(data["elements"][0])
    packed = gzip.compress(json.dumps(data).encode())
    payload.write_bytes(packed)
    digest = hashlib.sha256(packed).hexdigest()
    (folder / "SHA256SUMS").write_text(f"{digest}  bootstrap-static.json.gz\n")
    with pytest.raises(ValueError, match="snapshot"):
        audit(tmp_path)


def test_checksum_or_future_metadata_cannot_pass(tmp_path):
    from scripts.v31_injury_coverage import audit

    folder = _capture(tmp_path, 7, 1, 9, stamp="2026-08-07T10:00:01Z")
    with pytest.raises(ValueError, match="future"):
        audit(tmp_path)
    (folder / "bootstrap-static.json.gz").write_bytes(b"changed")
    with pytest.raises(ValueError, match="checksum"):
        audit(tmp_path)


def test_ambiguous_deadline_revision_stops_audit(tmp_path):
    from scripts.v31_injury_coverage import audit

    _capture(tmp_path, 7, 1, 9)
    _capture(tmp_path, 8, 1, 10)
    with pytest.raises(ValueError, match="deadline"):
        audit(tmp_path)


def test_cli_keeps_open_round_out_and_refuses_overwrite(tmp_path):
    from scripts.v31_injury_coverage import main

    _capture(tmp_path, 7, 1, 9)
    _capture(tmp_path, 8, 1, 9, hour="23")
    _capture(tmp_path, 9, 1, 9, hour="12")
    _capture(tmp_path, 14, 2, 15)
    out = tmp_path / "nested" / "review"
    args = ["--daily", str(tmp_path), "--output-dir", str(out)]
    main(args)
    assert json.loads((out / "summary.json").read_bytes())["selected_gws"] == [1]
    with (out / "coverage.csv").open(encoding="utf8", newline="") as file:
        assert next(iter(csv.DictReader(file)))["captured_at"].startswith("2026-08-08T23")
    with pytest.raises(FileExistsError):
        main(args)
