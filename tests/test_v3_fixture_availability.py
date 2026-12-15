"""Offline synthetic original forecasts, raw bootstraps and independent decisions."""

import hashlib
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from fpl.artifacts.prospective_points import artifact_bytes, build_artifact_rows
from fpl.jobs.audit_v3_availability import main
from fpl.validate.v3_fixture_availability import audit_availability
from tests.test_fixture_grain_transport import _artifact, _fixture_inputs, _players

type Data = dict[str, Any]


def encode(value: object) -> bytes:
    return json.dumps(value).encode()


def sample(
    status: str = "s",
    chance: int = 0,
    news: str = "Suspended until 25 Aug",
    *,
    next_gw: int = 1,
    role: str = "primary",
    team: int = 5,
    news_added: str | None = None,
) -> tuple[bytes, bytes]:
    a = _artifact()
    bootstrap = encode(
        {
            "events": [{"id": next_gw, "is_next": True}],
            "teams": [{"id": 5, "code": 105}, {"id": 6, "code": 106}],
            "elements": [
                {
                    "code": 11,
                    "team": team,
                    "status": status,
                    "chance_of_playing_next_round": chance,
                    "news": news,
                    "news_added": news_added,
                },
                {
                    "code": 22,
                    "team": 5,
                    "status": "a",
                    "chance_of_playing_next_round": None,
                    "news": "",
                },
            ],
        }
    )
    live = a.manifest.live_inputs.model_copy(
        update={"bootstrap_payload_sha256": hashlib.sha256(bootstrap).hexdigest()}
    )
    manifest = a.manifest.model_copy(
        update={
            "live_inputs": live,
            "gw_to": 2,
            "row_count": 4,
            "component_modes": {
                "forecast_role": role,
                "player_components.model": "comet_v3_full_engine",
            },
        }
    )
    p, q = _players()
    rows = build_artifact_rows(
        season="2026-27",
        gw_from=1,
        gw_to=2,
        players=(
            replace(
                p,
                availability_status=status,
                chance_of_playing=chance,
                availability_multiplier=chance / 100,
            ),
            q,
        ),
        fixtures=_fixture_inputs(),
    )
    return artifact_bytes(replace(a, manifest=manifest, rows=rows)), bootstrap


def with_player_contract(forecast: bytes, fault: str) -> bytes:
    first, rest = forecast.split(b"\n", 1)
    manifest = json.loads(first)
    manifest["contracts"]["player_components"] = {
        "name": "other_model" if fault == "name" else "comet_v3_full_engine",
        "version": "2" if fault == "version" else "1",
        "sha256": "a" * 64,
    }
    if fault != "legacy":
        manifest["component_modes"]["football_environment.provenance"] = json.dumps(
            {"football_engine_v3": {"config_sha256": ("b" if fault == "digest" else "a") * 64}}
        )
    return encode(manifest) + b"\n" + rest


@pytest.mark.parametrize("fault", ["name", "version", "digest", "matching", "legacy"])
def test_player_contract(tmp_path: Path, fault: str, capsys: pytest.CaptureFixture[str]) -> None:
    f, _ = sample()
    path = tmp_path / "forecast.jsonl"
    path.write_bytes(with_player_contract(f, fault))
    status = main(["--forecast", str(path)])
    output = capsys.readouterr().out
    if fault in {"matching", "legacy"}:
        assert status == 0 and json.loads(output)["player_model"] == "comet_v3_full_engine"
    else:
        assert status == 2 and not output


@pytest.mark.parametrize(
    "change",
    [
        {"distribution": [0, 1], "expected_points": 1, "availability_adjusted_expected_points": 1},
        {"distribution": [1, 1e-12]},
        {"distribution": [1 - 1e-12]},
        {"expected_points": 1e-12},
        {"availability_adjusted_expected_points": 1e-12},
        {"expected_bonus": 0.25},
    ],
)
def test_contradictory_blank(change: Data) -> None:
    f, b = sample()
    records = [json.loads(line) for line in f.splitlines()]
    blank = next(
        r for r in records if r["record_type"] == "forecast" and r["code"] == 22 and r["gw"] == 2
    )
    blank.update(change)
    with pytest.raises(ValueError, match="blank"):
        audit_availability(b"\n".join(map(encode, records)), b)


def test_missing_all_player_legs_does_not_make_a_club_blank() -> None:
    f, b = sample()
    records = [json.loads(line) for line in f.splitlines()]
    records[0]["player_fixture_row_count"] -= 1
    records = [r for r in records if not (r["record_type"] == "player_fixture" and r["code"] == 22)]
    for r in records:
        if r["record_type"] == "forecast" and r["code"] == 22 and r["gw"] == 1:
            r.update(fixture_ids=[], kickoff_times=[])
    missing, blank = audit_availability(b"\n".join(map(encode, records)), b, code=22)["rows"]
    assert missing["schedule"] == "missing" and missing["if_available_xp"] is None
    assert missing["raw_xp"] == pytest.approx(0.8)
    assert blank["schedule"] == "blank" and blank["if_available_xp"] == 0


def version(**changes: object) -> Data:
    return {
        "code": 11,
        "club_code": 105,
        "ban_id": "ban1",
        "source_id": "FA-123",
        "known_at": "2026-08-20T17:30:00Z",
        "reason": "red_card",
        "applicable_ban_verified": True,
        "competition": "EPL",
        "competition_verified": True,
        "intervening_schedule_verified": True,
        "decisions": [
            {
                "fixture": 1,
                "opponent_code": 106,
                "kickoff": "2026-08-22T14:00:00Z",
                "decision": "suspended",
                "remaining_before": 1,
            },
            {
                "fixture": 2,
                "opponent_code": 106,
                "kickoff": "2026-08-25T19:00:00Z",
                "decision": "eligible",
                "remaining_before": 0,
            },
        ],
        **changes,
    }


def proof(blob: bytes, *versions: Data) -> bytes:
    return encode(
        {
            "schema": "v3.1-suspensions",
            "season": "2026-27",
            "forecast_sha256": hashlib.sha256(blob).hexdigest(),
            "versions": versions,
        }
    )


def test_double_eligibility_is_not_a_projection() -> None:
    f, b = sample()
    report = audit_availability(f, b, proof(f, version()), code=11)
    assert report["audit_version"] == "v3.1-fixture-availability"
    double, blank = report["rows"]
    assert [leg["eligibility"] for leg in double["legs"]] == ["suspended", "eligible"]
    assert [leg["date_relation"] for leg in double["legs"]] == ["before", "on"]
    assert double["requires_new_simulation"]
    assert double["raw_xp"] == pytest.approx(1.1)
    assert double["adjusted_xp"] == 0
    assert double["if_available_xp"] is None
    assert all("raw_xp" not in leg for leg in double["legs"])
    assert blank["schedule"] == "blank" and blank["legs"] == []
    assert blank["input_role"] == "carried_forward"
    assert report["summary"]["affected_codes"] == [11]


@pytest.mark.parametrize(
    "change",
    [
        {"club_code": 107},
        {"competition": "FA Cup"},
        {"competition_verified": False},
        {"intervening_schedule_verified": False},
        {"decisions": []},
        {"withdrawn": True},
        {"ban_id": "new-ban"},
    ],
)
def test_latest_revision_blocks_stale_proof(change: Data) -> None:
    f, b = sample()
    v = version(**change)
    v["known_at"] = "2026-08-21T17:30:00Z"
    assert (
        audit_availability(f, b, proof(f, v, version()))["rows"][0]["legs"][1]["eligibility"]
        == "unknown"
    )


@pytest.mark.parametrize(
    "change", [{"kickoff": "2026-08-25T19:01:00Z"}, {"opponent_code": 105}, {"remaining_before": 1}]
)
def test_stale_or_contradictory_leg(change: Data) -> None:
    f, b = sample()
    v = version()
    v["decisions"][1].update(change)
    assert audit_availability(f, b, proof(f, v))["rows"][0]["legs"][1]["eligibility"] == "unknown"


def test_late_conflicting_missing_or_unverified() -> None:
    f, b = sample()
    late = version(known_at="2026-08-21T17:30:01Z")
    for evidence in (None, proof(f, late), proof(f, version(), version(withdrawn=True))):
        assert audit_availability(f, b, evidence)["rows"][0]["legs"][1]["eligibility"] == "unknown"
    row = audit_availability(f, None, proof(f, version()))["rows"][0]
    assert row["input_role"] == "unverified" and row["legs"][1]["eligibility"] == "unknown"
    result = audit_availability(f, b, proof(f, version(), {**late, "withdrawn": True}))
    assert result["rows"][0]["legs"][1]["eligibility"] == "eligible"


@pytest.mark.parametrize(
    ("news", "relation"),
    [
        ("Thigh injury - Expected back 21 Aug", "after"),
        ("Expected back 1 Jan", "before"),
        ("Expected back 31 Feb", "unknown"),
        ("Expected back 22 Aug or 25 Aug", "unknown"),
        ("Suspended until 21 Aug", "unknown"),
        ("", "unknown"),
    ],
)
def test_injury_is_advisory(news: str, relation: str) -> None:
    f, b = sample("d", 75, news)
    row, other, *_ = audit_availability(f, b, proof(f, version()))["rows"]
    assert row["legs"][0]["date_relation"] == relation
    assert row["legs"][1]["eligibility"] == "unknown" and not row["requires_new_simulation"]
    assert row["if_available_xp"] == row["raw_xp"]
    assert row["adjusted_xp"] == pytest.approx(0.825)
    assert other["chance_of_playing"] is None
    assert "Thigh" not in json.dumps(row)


def test_invalid_inputs_and_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    f, b = sample()
    for blob, raw in (sample(team=6), sample(next_gw=2), sample(role="shadow"), (f, b + b" ")):
        with pytest.raises(ValueError, match=r"bootstrap|primary"):
            audit_availability(blob, raw)
    with pytest.raises(ValueError, match="code"):
        audit_availability(f, b, code=999)
    with pytest.raises(ValueError, match="forecast"):
        audit_availability(f, b, proof(b, version()))
    with pytest.raises(ValueError, match="UTC"):
        audit_availability(f, b, proof(f, version(known_at="2026-08-21")))
    path = tmp_path / "f"
    path.write_bytes(f)
    assert main(["--forecast", str(path), "--code", "22"]) == 0
    assert json.loads(capsys.readouterr().out)["rows"][0]["code"] == 22
    assert main(["--forecast", str(path), "--bootstrap", str(path)]) == 2
    assert "bootstrap" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("news", "kind"),
    [
        ("Ineligible to face parent club - Expected back 22 Aug", "parent_club"),
        ("Expected back 22 Aug", None),
    ],
)
def test_parent_club_notice_is_only_advisory(news: str, kind: str | None) -> None:
    f, b = sample("n", 0, news)
    report = audit_availability(f, b, proof(f, version()), code=11)
    row = report["rows"][0]
    assert row["notice_kind"] == kind
    assert row["legs"][0]["date_relation"] == ("on" if kind else "unknown")
    assert row["legs"][1]["eligibility"] == "unknown"
    assert report["summary"]["zero_after_notice"]["parent_club"] == int(kind is not None)


def test_ban_cannot_increase_or_inherit_omitted_legs() -> None:
    f, b = sample()
    v = version()
    v["decisions"][0].update(decision="eligible", remaining_before=0)
    v["decisions"][1].update(decision="suspended", remaining_before=1)
    assert audit_availability(f, b, proof(f, v))["rows"][0]["legs"][0]["eligibility"] == "unknown"
    partial = version(known_at="2026-08-21T00:00:00Z")
    partial["decisions"].pop()
    assert (
        audit_availability(f, b, proof(f, version(), partial))["rows"][0]["legs"][1]["eligibility"]
        == "unknown"
    )


def test_proof_requires_applicable_ban_and_intervening_legs() -> None:
    f, b = sample()
    late_only = version()
    late_only["decisions"].pop(0)
    for v in (version(applicable_ban_verified=False), late_only):
        row = audit_availability(f, b, proof(f, v))["rows"][0]
        assert row["legs"][1]["eligibility"] == "unknown"


def test_midnight_london_and_missing_calendar_leg() -> None:
    f, b = sample(news="Suspended until 23 Aug")
    f = f.replace(b"2026-08-22T14:00:00", b"2026-08-22T23:30:00")
    first, second, *_ = audit_availability(f, b)["rows"]
    assert first["legs"][0]["date_relation"] == "on"
    assert second["schedule"] == "missing"
    assert second["raw_xp"] == second["adjusted_xp"] == pytest.approx(0.8)
    assert second["if_available_xp"] is None
    assert second["conditional_basis"] == "missing_coverage"


@pytest.mark.parametrize("reverse", [True, False])
def test_same_club_cannot_play_simultaneous_fixtures(reverse: bool) -> None:
    f, b = sample()
    f = f.replace(b"2026-08-25T19:00:00", b"2026-08-22T14:00:00")
    v = version()
    decisions = v["decisions"]
    decisions[1]["kickoff"] = decisions[0]["kickoff"]
    if reverse:
        decisions.reverse()
    with pytest.raises(ValueError, match="simultaneous"):
        audit_availability(f, b, proof(f, v))


def test_invalid_source_and_roster() -> None:
    f, b = sample()
    lines = f.splitlines()
    for line, fields in (
        (0, {"as_of": "2026-08-21T17:30:00"}),
        (0, {"as_of": "2026-08-10T00:00:00Z"}),
        (4, {"code": 99}),
    ):
        records = lines.copy()
        records[line] = encode({**json.loads(lines[line]), **fields})
        with pytest.raises(ValueError, match=r"UTC|bootstrap|roster|canonical"):
            audit_availability(b"\n".join(records), b)


def test_contradictory_next_round_chance_cannot_unlock_clearance() -> None:
    f, b = sample("s", 25)
    records = [json.loads(line) for line in f.splitlines()]
    for row in records:
        if row["record_type"] == "forecast" and row["code"] == 11:
            row.update(availability_multiplier=0.0, availability_adjusted_expected_points=0.0)
    corrupt = b"\n".join(map(encode, records))
    with pytest.raises(ValueError, match="overlay"):
        audit_availability(corrupt, b, proof(corrupt, version()))


def test_later_news_cannot_become_an_original_notice() -> None:
    f, b = sample(news_added="2026-08-13T00:00:01Z")
    with pytest.raises(ValueError, match="bootstrap"):
        audit_availability(f, b)


def test_later_week_decision_remains_tied_to_original_overlay() -> None:
    f, b = sample()
    records = [json.loads(line) for line in f.splitlines()]
    # Move the complete player-week and all corresponding legs to GW2.
    for record in records:
        if record["record_type"] == "forecast":
            record["gw"] = 3 - record["gw"]
        elif record["record_type"] != "manifest":
            record["gw"] = 2
    records[1:5] = records[3:5] + records[1:3]
    f = b"\n".join(map(encode, records))
    blank, double = audit_availability(f, b, proof(f, version()), code=11)["rows"]
    assert blank["input_role"] == "next_round"
    assert double["input_role"] == "carried_forward"
    assert double["legs"][1]["eligibility"] == "eligible"


def test_distinct_source_version_cannot_change_suspension_scope() -> None:
    f, b = sample()
    v = version(competition="Cup", known_at="2026-08-18T17:30:00Z")
    report = audit_availability(f, b, proof(f, v, version()))
    assert report["rows"][0]["legs"][1]["eligibility"] == "unknown"
