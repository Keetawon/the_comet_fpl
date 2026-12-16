from pathlib import Path
from unittest.mock import Mock

import pytest

from fpl.jobs.v31_matchup_shadow import _player, _score, _simulate, run_shadow
from fpl.jobs.v31_replay import check_pmf, write_report
from fpl.models.player_engine_v3 import PlayerPredictionV3
from tests.test_v3_score_evidence import MATCH, _predict


def test_pressure_and_timing_only_opt_in():
    runtime = Mock()
    runtime.football_engine.predict_fixture.return_value = MATCH
    runtime.player_engine.simulate_fixture.return_value = {}
    _predict(runtime, research_ratios={43: (0.9, 1.2)})
    assert runtime.football_engine.predict_fixture.call_args.kwargs["pressure_ratios"] == (0.9, 1.2)
    assert not runtime.player_engine.simulate_fixture.call_args.kwargs.get("coherent_exposure")
    _predict(runtime, coherent_exposure=True)
    assert runtime.player_engine.simulate_fixture.call_args.kwargs["coherent_exposure"]
    with pytest.raises(ValueError, match="coverage"):
        _predict(runtime, research_ratios={44: (1, 1)})
    with pytest.raises(ValueError, match="primary"):
        _predict(runtime, coherent_exposure=True, use_sdp_football_v3=False)
    with pytest.raises(ValueError, match="isolate"):
        _predict(runtime, coherent_exposure=True, research_ratios={43: (0.9, 1.2)})


def test_seed_check_repeats_only_unmodified_v3():
    call = Mock(return_value=({}, {}, {}))
    runs = list(_simulate(call, {43: (1.0, 1.0)}, {43: (0.95, 1.1)}, 42))
    assert [r[0] for r in runs] == ["v3", "paired_v3", "venue", "matchup", "exposure", "seed_check"]
    assert [c.kwargs["base_seed"] for c in call.call_args_list] == [42] * 5 + [43]
    assert [c.kwargs["paired_trials"] for c in call.call_args_list] == [False] + [True] * 4 + [
        False
    ]
    assert call.call_args.kwargs["research_ratios"] is None
    assert call.call_args.kwargs["coherent_exposure"] is False


def test_player_decision_pmf_applies_availability_once():
    p = PlayerPredictionV3(
        9, "Example", "FWD", 91, 5.0, 0.5, (0.5,) + (0.0,) * 9 + (0.5,), 0.3, 0.4, 0.8
    )
    row = _player(p, 0.6)
    assert row["decision_pmf"][0] == pytest.approx(0.7)
    assert row["decision_pmf"][10] == pytest.approx(0.3)
    assert row["xp"] == pytest.approx(3.0)
    assert row["p10"] == pytest.approx(0.3)
    assert row["p_play"] == pytest.approx(0.48)
    assert _player(p, 0)["if_available"] is None
    assert _player(p, 0)["xp"] == 0


def test_score_distinguishes_goals_from_winning_margin_and_reciprocal_cs():
    table = [[0.0] * 11 for _ in range(11)]
    table[3][2] = 0.4
    table[0][0] = 0.1
    table[5][0] = 0.2
    table[1][4] = 0.3
    row = _score(table)
    assert row["home"]["p3"] == pytest.approx(0.6)
    assert row["home"]["win_by_3"] == pytest.approx(0.2)
    assert row["home"]["nonloss"] == pytest.approx(0.7)
    assert row["home"]["cs"] == pytest.approx(0.3)
    assert row["away"]["cs"] == pytest.approx(0.1)
    assert row["away"]["win_by_3"] == pytest.approx(0.3)


def test_baseline_drift_and_incomplete_support_are_fatal():
    check_pmf((0.6, 0.4), (0.6, 0.4))
    for wrong in ((0.6, 0.4, 0.0), (0.61, 0.39), (float("nan"), 0.4)):
        with pytest.raises(ValueError, match="replay"):
            check_pmf((0.6, 0.4), wrong)


def test_reject_live_database_and_existing_output(tmp_path: Path):
    live = tmp_path / "sdp-primary-v2.duckdb"
    live.write_bytes(b"never read")
    with pytest.raises(ValueError, match="retained"):
        run_shadow(b"bad", live)
    path = tmp_path / "record.json"
    write_report(path, {"data": 1})
    original = path.read_bytes()
    with pytest.raises(FileExistsError):
        write_report(path, {"data": 2})
    assert path.read_bytes() == original


def test_checkpoint_digest_and_pending_wal_block_replay(tmp_path, monkeypatch):
    from fpl.jobs import v31_replay as job

    checkpoint = tmp_path / "forecast-source.duckdb"
    checkpoint.write_bytes(b"wrong retained source")
    manifest = Mock(database_sha256="0" * 64)
    monkeypatch.setattr(job, "read_evidence_forecast", lambda _: Mock(manifest=manifest))
    monkeypatch.setattr(
        job.duckdb, "connect", lambda *args, **kw: pytest.fail("unexpected DB open")
    )
    with pytest.raises(ValueError, match="database digest"):
        run_shadow(b"example", checkpoint)
    (tmp_path / "forecast-source.duckdb.wal").write_bytes(b"pending")
    with pytest.raises(ValueError, match="checkpointed"):
        run_shadow(b"example", checkpoint)
