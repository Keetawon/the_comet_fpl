"""Property-based regression suite for historical bugs & executable invariant counterexamples.

Part A (Mission [3]): Converts documented bugs from git history and AGENTS.md into
deterministic seeded randomized property tests (100-200 trials per property).

Part B (Mission [4]): Executable counterexample witnesses proving where implicit
production invariants fail to hold on current code (without editing frozen modules).
"""

from __future__ import annotations

import json
import math
import os
import random
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import polars as pl
import pytest

from fpl.jobs.operational_lock import operational_lock
from fpl.jobs.prospective_points_v1 import (
    ROSTERED_DECAY_ANCHOR,
    prior_season_appearance_rate,
    rostered_decay_minutes,
    rostered_decay_weight,
)
from fpl.models.attacking_baselines import poisson_pmf as attacking_poisson_pmf
from fpl.publish.dashboard_json import (
    _HORIZON_VALUE_DECIMAL_PLACES,
    _convolve_pmfs,
    _player_horizon_wire_players,
)
from fpl.publish.dashboard_scope import PUBLIC_PAYLOAD_LIMITS, validate_public_payload_sizes
from fpl.publish.public_dashboard import (
    PublicDashboardPackageError,
    _assert_public_safe,
    _is_sensitive_field,
)
from fpl.storage.sdp_runtime import (
    SdpHealthError,
    blocked_target_allowance,
    checked_match_metrics,
    checked_metrics,
    corroborated_zero_ibox,
    corroborated_zero_sot,
)
from fpl.validate.metrics import normalise as validate_normalise
from fpl.validate.metrics import poisson_pmf as stage_a_poisson_pmf

# =============================================================================
# PART A — HISTORICAL BUGS TURNED INTO RANDOMIZED PROPERTY TESTS (MISSION [3])
# =============================================================================


def test_property_poisson_pmf_exact_zero_and_valid_simplex() -> None:
    """Historical bug (post-Phase 3 audit): poisson_pmf previously carried a 1e-9 rate floor.

    Property:
    - rate == 0.0 yields exact degenerate point mass (1.0, 0.0, ..., 0.0).
    - For 200 random finite positive rates across [1e-12, 25.0], output is a valid
      probability simplex of length max_goals + 1 matching analytical P(0) = exp(-rate).
    - Any finite negative rate raises ValueError.
    """
    rng = random.Random(20261228)

    for max_goals in (1, 5, 10, 15):
        zero_pmf = attacking_poisson_pmf(0.0, max_goals=max_goals)
        assert zero_pmf == (1.0,) + (0.0,) * max_goals

    for _ in range(200):
        # Log-uniform span from 1e-12 up to 25.0
        rate = 10.0 ** rng.uniform(-12.0, math.log10(25.0))
        max_goals = rng.choice((3, 5, 10, 15))
        pmf = attacking_poisson_pmf(rate, max_goals=max_goals)

        assert len(pmf) == max_goals + 1
        assert all(math.isfinite(p) and 0.0 <= p <= 1.0 for p in pmf)
        assert math.isclose(math.fsum(pmf), 1.0, rel_tol=0.0, abs_tol=1e-12)
        assert math.isclose(pmf[0], math.exp(-rate), rel_tol=1e-9, abs_tol=1e-12)
        if rate > 0.0 and rate < 20.0:
            assert pmf[1] > 0.0

    for _ in range(50):
        neg = -(10.0 ** rng.uniform(-12.0, 3.0))
        with pytest.raises(ValueError, match="non-negative"):
            attacking_poisson_pmf(neg)


def test_property_rostered_decay_anchor_monotonicity_and_simplex() -> None:
    """Historical repair (2026-11-21): rostered_decay w(n) = 0.7 * c / (c + n).

    Property:
    - Exact n <= 0 anchor equals ROSTERED_DECAY_ANCHOR (0.7) for all c > 0.
    - Strictly decreasing in n for n >= 0 and c > 0, bounded in (0, 0.7].
    - Across 200 random 4-bin minutes distributions, rostered_decay_minutes always
      returns a valid simplex summing to 1.0 and preserves conditional when-playing shape.
    """
    rng = random.Random(20261121)

    for _ in range(100):
        c = rng.uniform(0.1, 20.0)
        assert rostered_decay_weight(0, c=c) == ROSTERED_DECAY_ANCHOR
        assert rostered_decay_weight(-rng.randint(1, 10), c=c) == ROSTERED_DECAY_ANCHOR
        prev = rostered_decay_weight(0, c=c)
        for n in range(1, 39):
            w = rostered_decay_weight(n, c=c)
            assert 0.0 < w < prev <= ROSTERED_DECAY_ANCHOR
            prev = w

    for _ in range(200):
        raw = [rng.random() for _ in range(4)]
        s = math.fsum(raw)
        minutes = (raw[0] / s, raw[1] / s, raw[2] / s, raw[3] / s)
        prior_rate = rng.random()
        prior_n = rng.randint(5, 38)
        rostered_gws = rng.randint(0, 38)
        decay_c = rng.uniform(0.25, 8.0)

        out = rostered_decay_minutes(
            minutes,
            prior_rate=prior_rate,
            prior_n=prior_n,
            rostered_gws=rostered_gws,
            decay_c=decay_c,
        )
        assert len(out) == 4
        assert all(math.isfinite(p) and 0.0 <= p <= 1.0 for p in out)
        assert math.isclose(math.fsum(out), 1.0, rel_tol=0.0, abs_tol=1e-12)

        # Conditional playing shape preservation when both old and new play mass are positive
        old_play = minutes[1] + minutes[2] + minutes[3]
        new_play = out[1] + out[2] + out[3]
        if old_play > 1e-6 and new_play > 1e-6:
            for i in (1, 2, 3):
                assert math.isclose(
                    out[i] / new_play,
                    minutes[i] / old_play,
                    rel_tol=1e-9,
                    abs_tol=1e-12,
                )

        # Insufficient prior rows or None prior leaves distribution untouched bit-for-bit
        assert (
            rostered_decay_minutes(
                minutes,
                prior_rate=None,
                prior_n=prior_n,
                rostered_gws=rostered_gws,
                decay_c=decay_c,
            )
            == minutes
        )
        assert (
            rostered_decay_minutes(
                minutes,
                prior_rate=prior_rate,
                prior_n=rng.randint(0, 4),
                rostered_gws=rostered_gws,
                decay_c=decay_c,
            )
            == minutes
        )


def test_property_unavailable_prior_min_appearances_jackson_defect() -> None:
    """Historical bug (2026-11-21 Defect 1): N.Jackson 38 zero-minute prior rows halved P(play).

    Property:
    - Across 100 random prior-season player histories on current_club path:
      * unavailable_prior_min_appearances=5 excludes players with < 5 appearances
        and preserves exact (apps / n, n) for players with >= 5 appearances.
      * unavailable_prior_min_appearances=None (frozen/seasonal callers) retains ALL
        players including 0-appearance seasons bit-for-bit.
    """
    rng = random.Random(2026112101)
    as_of = datetime(2026, 11, 21, 12, 0, tzinfo=UTC)
    base_kickoff = datetime(2025, 8, 16, 14, 0, tzinfo=UTC)

    records: list[dict[str, Any]] = []
    expected_apps: dict[int, tuple[int, int]] = {}
    current_club: dict[int, int] = {}

    for idx in range(100):
        code = 10000 + idx
        club = rng.randint(1, 20)
        current_club[code] = club
        total_rows = rng.randint(10, 38)
        # Ensure strong coverage of edge cases 0..6 plus higher appearance counts
        apps = rng.randint(0, 6) if idx < 40 else rng.randint(0, total_rows)
        expected_apps[code] = (apps, total_rows)

        played_flags = [1] * apps + [0] * (total_rows - apps)
        rng.shuffle(played_flags)
        for fixture_i, played in enumerate(played_flags, start=1):
            records.append(
                {
                    "code": code,
                    "season": "2025-26",
                    "fixture": fixture_i,
                    "kickoff_time": base_kickoff + timedelta(days=fixture_i * 7),
                    "minutes": rng.randint(1, 90) if played else 0,
                    "team_code": club,
                }
            )

    history = pl.DataFrame(records)

    with_rule = prior_season_appearance_rate(
        None,  # type: ignore[arg-type]  # bypassed when history + frontier_season supplied
        as_of,
        current_club=current_club,
        history=history,
        frontier_season="2025-26",
        unavailable_prior_min_appearances=5,
    )
    without_rule = prior_season_appearance_rate(
        None,  # type: ignore[arg-type]
        as_of,
        current_club=current_club,
        history=history,
        frontier_season="2025-26",
        unavailable_prior_min_appearances=None,
    )

    for code, (apps, total_rows) in expected_apps.items():
        # Legacy callers always keep the player's prior rate (even 0/38)
        assert code in without_rule
        rate_legacy, n_legacy = without_rule[code]
        assert n_legacy == total_rows
        assert math.isclose(rate_legacy, apps / total_rows, rel_tol=0.0, abs_tol=1e-12)

        # Prospective rostered_decay caller drops < 5 appearances (Jackson defect fix)
        if apps < 5:
            assert code not in with_rule
        else:
            assert code in with_rule
            assert with_rule[code] == without_rule[code]


def _valid_sdp_base_stats(*, total_shots: int, sot: int, ibox: int) -> dict[str, Any]:
    return {
        "expectedGoals": round(min(total_shots * 0.12, float(total_shots)), 2),
        "totalScoringAtt": total_shots,
        "ontargetScoringAtt": sot,
        "attemptsIbox": ibox,
        "touchesInOppBox": max(ibox, total_shots),
        "possessionPercentage": 50.0,
        "totalPass": 400,
        "accuratePass": 330,
    }


def test_property_sdp_corroborated_zero_sot_and_ibox_fail_closed() -> None:
    """Historical repair (2026-11-28): SDP zero-SOT / omitted attemptsIbox / blocked-shot xGOT.

    Property:
    - Valid corroborated zero-SOT shot partitions (150 random trials) pass without mutating
      raw input dicts.
    - Explicit None, non-zero official goals, broken shot partition, or ANY non-zero own or
      opponent conflict field strictly fails closed.
    - Outfield-blocked xGOT allowance passes up to sot + min(blocked, zone_target) and
      fails closed strictly above that cap.
    """
    rng = random.Random(20261128)

    for _ in range(150):
        off = rng.randint(0, 12)
        blocked = rng.randint(0, 8)
        total = off + blocked
        home_raw: dict[str, Any] = {
            "expectedGoals": round(min(total * 0.08, float(total)), 2),
            "totalScoringAtt": total,
            "attemptsIbox": min(total, rng.randint(0, total)),
            "touchesInOppBox": total + 5,
            "possessionPercentage": 48.0,
            "totalPass": 350,
            "accuratePass": 280,
        }
        if off > 0 or total == 0:
            home_raw["shotOffTarget"] = off
        if blocked > 0:
            home_raw["blockedScoringAtt"] = blocked

        away_raw = _valid_sdp_base_stats(total_shots=10, sot=4, ibox=6)
        raw_snapshot = dict(home_raw)

        assert corroborated_zero_sot(home_raw, official_goals=0, opponent_stats=away_raw) is True
        checked, used_corrob = checked_match_metrics(
            home_raw,
            away_raw,
            home_score=0,
            away_score=1,
            corroborate_zero_sot=True,
        )
        assert used_corrob is True
        assert checked["home"]["ontargetScoringAtt"] == 0.0
        # Raw dict must NEVER be mutated
        assert home_raw == raw_snapshot
        assert "ontargetScoringAtt" not in home_raw

        # Explicit null MUST fail closed
        explicit_null = {**home_raw, "ontargetScoringAtt": None}
        assert not corroborated_zero_sot(
            explicit_null, official_goals=0, opponent_stats=away_raw
        )

        # Official goal > 0 MUST fail closed
        assert corroborated_zero_sot(home_raw, official_goals=1, opponent_stats=away_raw) is False

        # Contradictory opponent save MUST fail closed
        opp_with_save = {**away_raw, "saves": 1}
        assert not corroborated_zero_sot(
            home_raw, official_goals=0, opponent_stats=opp_with_save
        )

        # Contradictory own xGOT MUST fail closed
        own_with_xgot = {**home_raw, "expectedGoalsOnTarget": 0.15}
        assert not corroborated_zero_sot(
            own_with_xgot, official_goals=0, opponent_stats=away_raw
        )

        # Broken shot partition MUST fail closed when total > 0
        if total > 0:
            broken = {**home_raw, "totalScoringAtt": total + 1}
            assert corroborated_zero_sot(broken, official_goals=0, opponent_stats=away_raw) is False

        # Corroborated omitted attemptsIbox only when total == 0 or attemptsObox == total
        obox_only = {k: v for k, v in home_raw.items() if k != "attemptsIbox"}
        obox_only["attemptsObox"] = total
        assert corroborated_zero_ibox(obox_only) is True
        assert corroborated_zero_ibox({**obox_only, "attemptsIbox": None}) is False
        if total > 0:
            assert corroborated_zero_ibox({**obox_only, "attemptsObox": total - 1}) is False

    # Outfield-blocked xGOT allowance cap property
    for _ in range(100):
        sot = rng.randint(0, 6)
        blocked = rng.randint(1, 5)
        off = rng.randint(0, 6)
        total = sot + blocked + off
        zone_target = rng.randint(1, blocked + 2)
        stats = {
            **_valid_sdp_base_stats(total_shots=total, sot=sot, ibox=min(total, sot + blocked)),
            "blockedScoringAtt": blocked,
            "shotOffTarget": off,
            "attIboxTarget": zone_target,
        }
        allowance = blocked_target_allowance(stats, sot=float(sot), total=float(total))
        assert allowance == min(blocked, zone_target)
        cap = float(sot + allowance)

        ok_stats = {**stats, "expectedGoalsOnTarget": min(float(total), cap)}
        assert checked_metrics(ok_stats)["expectedGoalsOnTarget"] == min(float(total), cap)

        if cap + 0.05 <= float(total):
            bad_stats = {**stats, "expectedGoalsOnTarget": cap + 0.05}
            with pytest.raises(SdpHealthError):
                checked_metrics(bad_stats)


def test_property_horizon_convolution_and_wire_quantisation() -> None:
    """Historical bug (bfb8ace): horizon wire rounding must preserve monotonicity & bounds.

    Property (150 randomized multi-GW discrete PMF sequences):
    - _convolve_pmfs preserves unit probability mass, non-negativity, support length,
      and exact expectation linearity E[sum X_t] == sum E[X_t].
    - _player_horizon_wire_players preserves:
      * interior probability bounds (0 < p < 1 => quantum <= wire(p) <= 1 - quantum),
      * threshold monotonicity (p_ge_2 >= p_ge_4 >= p_ge_6 >= p_ge_10 >= p_ge_15),
      * disjoint conservation (wire(p_le_2) + wire(p_ge_4) <= 1.0 under banker's rounding).
    """
    rng = random.Random(20261201)
    quantum = 10**-_HORIZON_VALUE_DECIMAL_PLACES

    def tail(pmf: tuple[float, ...], threshold: int) -> float:
        return min(1.0, max(0.0, math.fsum(pmf[threshold:]))) if threshold < len(pmf) else 0.0

    for trial in range(150):
        n_gws = rng.randint(2, 5)
        gws_pmfs: list[tuple[float, ...]] = []
        for _ in range(n_gws):
            support = rng.randint(6, 18)
            weights = [rng.random() ** 3 for _ in range(support)]
            total = math.fsum(weights)
            gws_pmfs.append(tuple(w / total for w in weights))

        conv = gws_pmfs[0]
        expected_mean = math.fsum(k * p for k, p in enumerate(gws_pmfs[0]))
        expected_len = len(gws_pmfs[0])
        for nxt in gws_pmfs[1:]:
            conv = _convolve_pmfs(conv, nxt)
            expected_mean += math.fsum(k * p for k, p in enumerate(nxt))
            expected_len += len(nxt) - 1

        assert len(conv) == expected_len
        assert all(p >= 0.0 for p in conv)
        assert math.isclose(math.fsum(conv), 1.0, rel_tol=0.0, abs_tol=1e-12)
        conv_mean = math.fsum(k * p for k, p in enumerate(conv))
        assert math.isclose(conv_mean, expected_mean, rel_tol=1e-9, abs_tol=1e-12)

        p_le_2 = min(1.0, max(0.0, math.fsum(conv[:3])))
        horizon_row = {
            "gw_to": 10 + n_gws,
            "xp": conv_mean,
            "p_le_2": p_le_2,
            "p_ge_2": tail(conv, 2),
            "p_ge_4": tail(conv, 4),
            "p_ge_6": tail(conv, 6),
            "p_ge_10": tail(conv, 10),
            "p_ge_15": tail(conv, 15),
        }
        stub_models = SimpleNamespace(
            player_horizons=(
                {
                    "run_id": f"run-{trial}",
                    "season": "2026-27",
                    "code": 1000 + trial,
                    "horizons": [horizon_row],
                },
            ),
        )
        wire_rows = _player_horizon_wire_players(stub_models)  # type: ignore[arg-type]
        wire = wire_rows[0]["horizons"][0]
        # Layout: [gw_to, xp, p_le_2, p_ge_2, p_ge_4, p_ge_6, p_ge_10, p_ge_15]
        _, _, w_le_2, w_ge_2, w_ge_4, w_ge_6, w_ge_10, w_ge_15 = wire

        # Exact interior boundary preservation
        for raw_p, wire_p in (
            (horizon_row["p_le_2"], w_le_2),
            (horizon_row["p_ge_2"], w_ge_2),
            (horizon_row["p_ge_4"], w_ge_4),
            (horizon_row["p_ge_6"], w_ge_6),
            (horizon_row["p_ge_10"], w_ge_10),
            (horizon_row["p_ge_15"], w_ge_15),
        ):
            if raw_p == 0.0:
                assert wire_p == 0.0
            elif raw_p == 1.0:
                assert wire_p == 1.0
            else:
                assert quantum <= wire_p <= 1.0 - quantum

        # Non-increasing tail probabilities
        assert w_ge_2 >= w_ge_4 >= w_ge_6 >= w_ge_10 >= w_ge_15

        # Disjoint events X <= 2 and X >= 4 conserve wire(p_le_2) + wire(p_ge_4) <= 1.0
        assert w_le_2 + w_ge_4 <= 1.0 + 1e-12


def test_property_public_sanitizer_rejects_known_secrets_at_arbitrary_depth() -> None:
    """Historical hardening (2026-09-15/17): public export must reject secrets, paths, emails.

    Property: Across 100 random nested JSON structures of depth 1..5, injecting any known
    sensitive key, absolute path, email, or manager-id string raises PublicDashboardPackageError.
    """
    rng = random.Random(20260917)
    bad_keys = [
        "token",
        "secret",
        "password",
        "manager_id",
        "entry_id",
        "api_key",
        "user_custom",
        "ownerEmail",
        "sessionCookie",
    ]
    bad_values = [
        "user_custom",
        "owner@example.com",
        "manager_id: 987654",
        "C:\\Users\\owner\\secret.json",
        "/etc/passwd",
    ]

    for _ in range(100):
        depth = rng.randint(1, 5)
        if rng.random() < 0.5:
            leaf: Any = {rng.choice(bad_keys): "safe_value"}
        else:
            leaf = {"note": rng.choice(bad_values)}

        doc: Any = leaf
        for level in range(depth):
            doc = {"safe_branch": doc, "count": level} if level % 2 == 0 else [{"ok": True}, doc]

        with pytest.raises(PublicDashboardPackageError):
            _assert_public_safe(doc)


# =============================================================================
# PART B — EXECUTABLE COUNTEREXAMPLES TO IMPLICIT INVARIANTS (MISSION [4])
# =============================================================================


def test_counterexample_6_poisson_pmf_silently_returns_nan_for_non_finite_rates() -> None:
    """COUNTEREXAMPLE 6: Both poisson_pmf implementations and normalise() accept NaN/Inf.

    Implicit invariant: Probability constructors must reject invalid non-finite inputs
    or return a valid finite simplex summing to 1.0.
    Witness: `if rate < 0` evaluates False for `float('nan')`, and `0 * float('inf')`
    produces `nan` at `goals=0`, so both `attacking_baselines.poisson_pmf` and
    `validate.metrics.poisson_pmf` silently return all-NaN tuples instead of raising.
    """
    for bad_rate in (float("nan"), float("inf")):
        pmf_attack = attacking_poisson_pmf(bad_rate)
        assert all(math.isnan(p) for p in pmf_attack)

        pmf_stage_a = stage_a_poisson_pmf(bad_rate)
        assert any(math.isnan(p) for p in pmf_stage_a)

    # Similarly, validate.metrics.normalise checks `total <= 0`, which is False for NaN!
    bad_norm = validate_normalise([float("nan"), 1.0])
    assert all(math.isnan(p) for p in bad_norm)


def test_counterexample_7_operational_lock_pid_recycling_deadlock() -> None:
    """COUNTEREXAMPLE 7: operational_lock fails to distinguish recycled OS PIDs.

    Implicit invariant: A stale lockfile left behind after a reboot/crash should be
    distinguishable from an active owner via process creation time / command identity.
    Witness: Lock metadata records `started_at`, yet `_recover()` inspects ONLY `_pid_alive(pid)`.
    When an old crashed lockfile (48 hours ago) has a PID later reassigned by Windows to
    an unrelated live process (witnessed here with `os.getpid()`), `operational_lock`
    permanently refuses recovery with FileExistsError (observed in prod on 2026-12-25).
    """
    with tempfile.TemporaryDirectory(prefix="fpl_ce7_") as tmp_dir:
        lock_path = Path(tmp_dir) / "dashboard-publish.lock"
        stale_started_at = (datetime.now(UTC) - timedelta(days=2)).isoformat()
        lock_path.write_text(
            json.dumps(
                {"pid": os.getpid(), "started_at": stale_started_at, "id": "dead-before-reboot"}
            ),
            encoding="utf-8",
        )

        with pytest.raises(FileExistsError, match="operational lock owner is active or unknown"):
            with operational_lock(lock_path):
                pass


def test_counterexample_8_dashboard_scope_payload_limits_omits_sdp_stats() -> None:
    """COUNTEREXAMPLE 8: validate_public_payload_sizes omits sdp/sdp_stats.json & sidecars.

    Implicit invariant: No published JSON asset may silently exceed the mobile payload cap.
    Witness: PUBLIC_PAYLOAD_LIMITS bounds 6 root files (15-20 MB max) but omits
    `sdp/sdp_stats.json`, allowing a 32 MB+ file (actual live size: 31.99 MB) to pass
    pre-publish validation completely unchecked.
    """
    with tempfile.TemporaryDirectory(prefix="fpl_ce8_") as tmp_dir:
        root = Path(tmp_dir)
        for filename in PUBLIC_PAYLOAD_LIMITS:
            (root / filename).write_bytes(b"{}")

        sdp_dir = root / "sdp"
        sdp_dir.mkdir()
        oversized_sdp = sdp_dir / "sdp_stats.json"
        # Sparse 32 MiB file (fast on NTFS, exact st_size == 33,554,432 bytes)
        with oversized_sdp.open("wb") as handle:
            handle.seek(32 * 1024 * 1024 - 1)
            handle.write(b"\0")

        assert oversized_sdp.stat().st_size == 32 * 1024 * 1024
        assert "sdp/sdp_stats.json" not in PUBLIC_PAYLOAD_LIMITS
        # Validation silently succeeds despite 32 MiB public JSON asset!
        validate_public_payload_sizes(root)


def test_counterexample_9_public_sanitizer_prefixed_keys_and_embedded_secrets() -> None:
    """COUNTEREXAMPLE 9: _assert_public_safe misses prefixed sensitive keys & embedded paths/tokens.

    Implicit invariant: Public export sanitization must block API keys, FPL entry IDs,
    bearer tokens, and local filesystem paths anywhere in exported JSON.
    Witnesses:
    1. `_SENSITIVE_FIELD_NAMES` requires exact normalized match while `_SENSITIVE_KEY_TOKENS`
       omits `api`, `key`, `entry`, `auth`, `authorization` — so `zai_api_key`, `fpl_entry_id`,
       `provider_private_key`, and `x_authorization` all bypass `_is_sensitive_field()`.
    2. `_PRIVATE_STRING_PATTERNS` does not inspect Bearer tokens or `?api_key=` query strings.
    3. `_is_absolute_path()` checks only if the entire string starts with a root, missing
       local paths embedded inside error/provenance strings.
    """
    for bypassed_key in ("zai_api_key", "fpl_entry_id", "provider_private_key", "x_authorization"):
        assert _is_sensitive_field(bypassed_key) is False

    leaky_document = {
        "zai_api_key": "sk-live-secret-key-0001",
        "fpl_entry_id": 1234567,
        "provider_private_key": "-----BEGIN PRIVATE KEY-----",
        "x_authorization": "Bearer eyJhbGciOiJIUzI1NiJ9.secret",
        "error_message": r"Failed reading D:\Personal\fpl-operations\live.duckdb",
        "debug_url": "https://api.example.com/v1/data?api_key=supersecret999",
    }
    # All 6 leaks pass `_assert_public_safe` without raising!
    _assert_public_safe(leaky_document)


def test_counterexample_10_sdp_checked_match_metrics_ignores_possession_conservation() -> None:
    """COUNTEREXAMPLE 10: checked_match_metrics validates home/away possession independently.

    Implicit invariant: In a single football match, home + away possession percentages
    must sum to ~100% (within rounding tolerance), not 190%.
    Witness: `checked_match_metrics` calls `checked_metrics` independently on each side,
    checking only `0 <= possessionPercentage <= 100` per side and accepting 95% + 95% = 190%.
    """
    home = {**_valid_sdp_base_stats(total_shots=12, sot=5, ibox=8), "possessionPercentage": 95.0}
    away = {**_valid_sdp_base_stats(total_shots=10, sot=4, ibox=6), "possessionPercentage": 95.0}

    checked, _ = checked_match_metrics(
        home,
        away,
        home_score=1,
        away_score=1,
        corroborate_zero_sot=True,
    )
    home_poss = checked["home"]["possessionPercentage"]
    away_poss = checked["away"]["possessionPercentage"]
    assert home_poss is not None and away_poss is not None
    assert home_poss + away_poss == 190.0
