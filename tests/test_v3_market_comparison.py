"""Offline market comparisons with a deliberately correlated synthetic distribution."""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from fpl.artifacts.prospective_points import (
    ContractIdentity,
    ForecastTeamFixtureRow,
    ProspectivePointsArtifact,
    artifact_bytes,
)
from fpl.jobs.compare_v3_markets import main
from fpl.validate.v3_market_comparison import compare_markets
from tests.test_prospective_points_artifact import HASH, _manifest

type Data = dict[str, Any]
DEADLINE = "2026-08-21T18:00:00Z"
RECORDED = "2026-08-21T17:40:00Z"
QUOTE: Data = {
    "provider": "A",
    "season": "2026-27",
    "gw": 1,
    "fixture": 10,
    "home_code": 11,
    "away_code": 22,
    "observed_at": "2026-08-21T17:30:00Z",
    "market": "home_clean_sheet",
    "prices": {"yes": 2, "no": 2},
}
RESULT = {**QUOTE, "market": "result", "prices": {"home": 2, "draw": 3.5, "away": 4}}


def forecast(*, legacy: bool = False, role: str = "primary", bad_side: bool = False) -> bytes:
    grid = [
        [
            {(1, 0): 0.5, (0, 2): 0.25, (1, 1): 0.125, (10, 10): 0.125}.get((x, y), 0.0)
            for y in range(11)
        ]
        for x in range(11)
    ]
    sides = []
    fixtures = {}
    for fixture in (10, 11):
        evidence = {
            "version": "3.1",
            "engine": "football_engine_v3",
            "season": "2026-27",
            "gw": 1,
            "fixture": fixture,
            "home_code": 11,
            "away_code": 22,
            "tail_from": 10,
            "joint_grid": grid,
            "p_home_win": 0.5,
            "p_draw": 0.25,
            "p_away_win": 0.25,
        }
        fixtures[str(fixture)] = {
            "lambda_home": 1.875,
            "lambda_away": 1.875,
            "cs_home": 0.5,
            "cs_away": 0.25,
            "score_evidence": evidence,
        }
        for team in (1, 2):
            pmf = tuple(map(sum, grid if team == 1 else zip(*grid, strict=True)))
            sides.append(
                ForecastTeamFixtureRow(
                    season="2026-27",
                    gw=1,
                    fixture=fixture,
                    kickoff_time=datetime(2026, 8, 22 + fixture - 10, 14, tzinfo=UTC),
                    team_id=team,
                    team_code=11 * team,
                    opponent_team_id=3 - team,
                    was_home=team == 1 or bad_side,
                    lambda_for=1.875,
                    lambda_against=1.875,
                    probability_clean_sheet=0.5 if team == 1 else 0.25,
                    goals_for_distribution=pmf,
                    stage_a_league_average_team=False,
                )
            )
    modes = {"forecast_role": role, "football_environment.primary": "sdp_v2"}
    base = _manifest(4)
    contracts = dict(base.contracts)
    if not legacy:
        model = "comet_v3_full_engine"
        modes["player_components.model"] = model
        contracts["player_components"] = ContractIdentity(name=model, version="1", sha256=HASH)
        modes["football_environment.provenance"] = json.dumps(
            {"football_engine_v3": {"config_sha256": HASH, "fixtures": fixtures}}
        )
    manifest = base.model_copy(
        update={
            "roster_size": 0,
            "row_count": 0,
            "schema_version": 2,
            "player_fixture_row_count": 0,
            "team_fixture_row_count": 4,
            "component_modes": modes,
            "contracts": contracts,
        }
    )
    return artifact_bytes(
        ProspectivePointsArtifact(manifest=manifest, rows=(), team_fixture_rows=tuple(sides))
    )


def compare(*quotes: Data, legacy: bool = False) -> Data:
    return compare_markets(
        forecast(legacy=legacy),
        json.dumps(quotes).encode(),
        deadline=DEADLINE,
        recorded_at=RECORDED,
    )


def test_correlated_scores_overround_and_sides() -> None:
    report = compare(
        RESULT,
        QUOTE,
        *[{**QUOTE, "market": m} for m in ("away_clean_sheet", "both_score", "over_2_5")],
    )
    rows = {r["market"]: r for r in report["rows"] if r["fixture"] == 10}
    result = rows["result"]
    assert result["prices"] == RESULT["prices"]
    assert result["overround"] == pytest.approx(1 / 28)
    assert result["implied"] == pytest.approx({"home": 14 / 29, "draw": 8 / 29, "away": 7 / 29})
    assert result["comet"] == {"home": 0.5, "draw": 0.25, "away": 0.25}
    assert result["gap_pp"]["draw"] == pytest.approx(100 * (0.25 - 8 / 29))
    assert rows["home_clean_sheet"]["comet"]["yes"] == 0.5
    assert rows["away_clean_sheet"]["comet"]["yes"] == 0.25
    assert rows["both_score"]["comet"]["yes"] == 0.25
    assert rows["over_2_5"]["comet"] == {"yes": 0.125, "no": 0.875}
    assert result["lead"] == 1 and "10+" in report["tail_semantics"]
    assert report["forecast_sha256"] == hashlib.sha256(forecast()).hexdigest()
    assert report["coverage"]["compared"] == 5
    assert report["coverage"]["missing_quote"] == 5


def test_legacy_no_grid() -> None:
    report = compare(RESULT, QUOTE, legacy=True)
    rows = {r["market"]: r for r in report["rows"] if r["fixture"] == 10}
    assert rows["result"]["status"] == "missing_score_evidence"
    assert rows["result"]["comet"] is None and rows["result"]["gap_pp"] is None
    assert rows["home_clean_sheet"]["comet"]["yes"] == 0.5


def test_filter_before_selection_and_never_pool_books() -> None:
    quotes = [
        QUOTE,
        {**QUOTE, "provider": "B"},
        {**QUOTE, "observed_at": "2026-08-21T17:29:59Z"},
        {**QUOTE, "observed_at": "2026-08-21T17:30:01Z"},
        {**QUOTE, "observed_at": "2026-08-22T14:00:00Z"},
        {**QUOTE, "home_code": 22, "away_code": 11},
        {**QUOTE, "gw": 2},
        {**QUOTE, "fixture": 12},
        {**QUOTE, "season": "2025-26"},
    ]
    report = compare(*quotes)
    assert report == compare(*reversed(quotes))
    assert report["excluded"] == {
        "superseded": 1,
        "after_cutoff": 1,
        "in_play": 1,
        "identity_mismatch": 4,
    }
    assert [
        (r["provider"], r["observed_at"].replace("+00:00", "Z"))
        for r in report["rows"]
        if r["status"] == "compared"
    ] == [("A", QUOTE["observed_at"]), ("B", QUOTE["observed_at"])]


@pytest.mark.parametrize(
    "change",
    [
        {"prices": {"yes": 1, "no": 2}},
        {"prices": {"yes": True, "no": 2}},
        {"prices": {"yes": "2", "no": 2}},
        {"prices": {"yes": 2}},
        {"prices": {"yes": 3, "no": 2, "draw": 3}},
        {"prices": {"yes": float("inf"), "no": 2}},
        {"market": "unknown"},
        {"extra": 1},
        {"gw": True},
        {"observed_at": "2026-08-21T17:00:00"},
    ],
)
def test_invalid_quote(change: Data) -> None:
    with pytest.raises(ValueError, match=r".+"):
        compare({**QUOTE, **change})


def test_duplicate_instant_and_earlier_recording() -> None:
    with pytest.raises(ValueError, match="duplicate eligible"):
        compare(QUOTE, {**QUOTE, "observed_at": "2026-08-21T17:30:00+00:00"})
    report = compare_markets(
        forecast(),
        json.dumps([QUOTE]).encode(),
        deadline=DEADLINE,
        recorded_at="2026-08-21T17:29:59Z",
    )
    assert report["review"] == ["legacy_cutoff_after_recording"]
    assert report["excluded"] == {"after_cutoff": 1}
    assert report["coverage"] == {"missing_quote": 10}


def test_empty_input_preserves_fixture_population() -> None:
    report = compare()
    assert report["coverage"] == {"missing_quote": 10}
    assert {r["fixture"] for r in report["rows"]} == {10, 11}
    assert all(r["provider"] is None for r in report["rows"])


def test_forecast_contract() -> None:
    for blob, recorded in [
        (forecast(role="shadow_incumbent"), RECORDED),
        (forecast(legacy=True, bad_side=True), RECORDED),
        (forecast(), "2026-08-21T18:00:01Z"),
    ]:
        with pytest.raises(ValueError, match=r".+"):
            compare_markets(blob, b"[]", deadline=DEADLINE, recorded_at=recorded)


def test_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "forecast.jsonl"
    path.write_bytes(forecast())
    quotes = tmp_path / "quotes.json"
    quotes.write_text(json.dumps([RESULT]))
    args = [
        "--forecast",
        str(path),
        "--quotes",
        str(quotes),
        "--deadline",
        DEADLINE,
        "--recorded-at",
        RECORDED,
    ]
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out) == compare(RESULT)
    quotes.write_text('[{"gw":1,"gw":2}]')
    with pytest.raises(SystemExit) as error:
        main(args)
    assert error.value.code == 2
    assert "duplicate" in capsys.readouterr().err


def _legacy_second_fixture(home_code: int | None, away_code: int, away_id: int = 2) -> bytes:
    rows = [json.loads(line) for line in forecast(legacy=True).splitlines()]
    rows[-2].update(team_code=home_code, opponent_team_id=away_id)
    rows[-1].update(team_code=away_code, team_id=away_id)
    return b"".join(json.dumps(row).encode() + b"\n" for row in rows)


@pytest.mark.parametrize(("home", "away", "away_id"), [(33, 22, 2), (11, 22, 3), (22, 11, 2)])
def test_team_code_identity_is_one_to_one_across_fixtures(
    home: int, away: int, away_id: int
) -> None:
    quote = {**QUOTE, "fixture": 11, "home_code": home, "away_code": away}
    with pytest.raises(ValueError, match="team identity"):
        compare_markets(
            _legacy_second_fixture(home, away, away_id),
            json.dumps([quote]).encode(),
            deadline=DEADLINE,
            recorded_at=RECORDED,
        )


def test_missing_code_is_not_inferred_from_other_fixture() -> None:
    payload = json.dumps([QUOTE, {**QUOTE, "fixture": 11}]).encode()
    report = compare_markets(
        _legacy_second_fixture(None, 22), payload, deadline=DEADLINE, recorded_at=RECORDED
    )
    assert report["coverage"] == {"compared": 1, "missing_quote": 4, "missing_team_code": 5}


def test_market_reader_rejects_coerced_forecast_ids() -> None:
    rows = forecast(legacy=True).splitlines()
    rows[-1] = json.dumps({**json.loads(rows[-1]), "team_id": "2"}).encode()
    with pytest.raises(ValueError, match="team_id"):
        compare_markets(b"\n".join(rows), b"[]", deadline=DEADLINE, recorded_at=RECORDED)
