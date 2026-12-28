"""Prospective full-points xP over a multi-gameweek horizon (DEVELOPMENT-ONLY).

    python -m fpl.jobs.prospective_points_v1                     # GW1-5 2026/27 at the GW1 deadline
    python -m fpl.jobs.prospective_points_v1 --gw-from 1 --gw-to 6  # extend the planning horizon

This is the **prospective sibling** of the Stage D v3 walk-forward (`points_harness_v3`). It fits
the best-development component suite (minutes V3; the **team-coupled minutes-gated goals Candidate
V3** by default, or the independent goals V1 via ``--attacking v1``; assists V1; team goals-conceded
from the promoted Stage A `trailing_goals_attack_defence`; GK saves V1; DC V1) plus the fold-local
point-in-time BPS residual, all on the archive under the strict cutoff ``kickoff_time < as_of``,
then composes a per-player-fixture **full points** distribution (including bonus) for every fixture
in the requested *future* gameweeks. It scores nothing -- those gameweeks have not been played --
and emits the distribution, its expected points, and an aggregate expected-points total per player
across the horizon. The multi-gameweek horizon is the FPL transfer-planning use case: an extra
transfer costs a -4 hit, so a squad is planned several gameweeks ahead against one *current-form*
information set.

**Everything here is DEVELOPMENT-ONLY and NOT a validated production forecast.** Every component is
an unpromoted development-stage estimator carrying the unversioned historical proxies of its stage,
and this composition adds them independently (no team-goal conservation). Its point-in-time safety
is real -- the versioned live registry selects the roster, the versioned live schedule supplies the
fixtures, and every trailing history obeys ``kickoff_time < as_of`` -- but validity is established
prospectively as 2026/27 accrues, not here.

Prospective-specific behaviour, all documented in the output record:

  * **Current-form / frozen horizon.** All trailing windows are frozen at ``as_of``; GW2..N reuse
    the same information set as GW1 (no in-season update) -- the correct forecast at one deadline.
  * **Goals are team-coupled and opponent-aware by default (Candidate V3).** The Stage A team-goal
    expectation ``lambda_team`` (itself opponent/venue-modulated) is allocated among a club's
    players by a minutes-gated trailing attacking share, conserving the team total -- so a player's
    goals respond to the opponent across the horizon. The share signal is **xG in the xG era by
    default** (``--share-signal auto``; FPL xG embeds penalty xG, so a clinical finisher / penalty
    taker takes a larger, grounded share), overridable with ``--share-signal threat``. **Assists are
    team-coupled by default too** (``--assists coupled``): the club's assisted-goal expectation
    (``lambda_team * measured assist_rate``, ~0.90) is allocated by an xA-share (creativity pre-xG),
    so a genuine creator takes a large assist share; ``--assists v1`` reverts to independent per-
    player assists, and ``--attacking v1`` reverts goals.
  * **Appearance: prior-season nailed-ness under a rostered-decay weight (default).**
    The recent appearance estimate is the *equal-weighted* average of the last five
    matches -- no recency weight, which would otherwise land hardest on the dead-rubber
    final gameweek (measured: equal weighting predicts a next-season opener better than a
    recency-weighted window, overall MAE 0.223 vs 0.234, goalkeepers 0.181 vs 0.195) --
    then blended with the player's full prior-season appearance rate under
    ``w(n) = 0.7 * c / (c + n)`` over the player's rostered current-season gameweeks
    (``--appearance rostered_decay``, default since 2026-11-21: the single pre-registered
    evaluation at ``results/appearance_decay_evaluation_v1.json`` passed all three
    default-switch gates -- held-out 2025-26 mean log loss 0.43697 vs the calendar
    weight's 0.48159, every phase improving). The prior-season rate itself carries the
    not-available-to-the-club rule: a prior season with fewer than five appearances
    (loaned abroad / out all season) carries no prior at all -- it cannot distinguish
    unavailability from fringe rotation and reads "benched all season" (measured:
    N.Jackson's 38 zero-minute 2025-26 rows halved his November P(play) to ~0.45).
    ``--appearance seasonal`` keeps the shipped calendar weight (0.7 Aug/Sep, 0.5
    Oct/Nov, 0 from December) bit-for-bit; ``--appearance model`` uses the raw
    recency-weighted model distribution. Even so, cross-season appearance is genuinely
    uncertain (measured MAE ~0.22; nailed-last-season players average ~0.78 early next
    season).
  * **Promoted clubs get league-average team strength.** ``trailing_goals_attack_defence`` keys
    attack and defence on ``team_code``; a club with no archive history (a genuine cold-start
    promotion) falls back to the league-average multiplier (1.0), not the promoted prior. Flagged.
  * **Trailing-history eligibility (owner rule, 2026-08-17).** Every per-player trailing signal
    -- the minutes window, the prior-season appearance rate, the xG/xA share signals, and the
    ICT bonus proxies -- reads only rows from the most recent archived season (any club) or rows
    recorded at the player's CURRENT club. Older rows at a former club are dropped: measured
    instance, a player whose only archive line was an ever-present season at a club he then left
    for two non-archive years read as a 0.93-ever-present nailed starter carrying a 22% creator
    share for his new (promoted) club. Such a player is a genuine cold start (position priors,
    pooled share fill, zero ICT), and his artifact row is flagged cold-start rather than
    transfer. Recent-season rows at a former club stay eligible -- a player's share travels while
    the team scale does not. The frozen Phase 4 EV backtest adapter keeps the unfiltered
    semantics of its immutable 2026-08-07 run.
  * **No transfer rescaling.** Stage C V1 carries a transferred player's own trailing rate to his
    new club without rescaling to the destination team's scale (a documented Stage C V1 limitation).
  * **Availability overlay.** V3 also uses the cutoff-known probabilities in team sheets and
    missing-player impact, with dated suspensions resolved per fixture. Earlier player engines
    report a player-level overlay alongside raw expected points.
  * **BPS residual proxies are trailing.** A future fixture has no realised ICT, so the BPS
    residual's ``influence`` / ``creativity`` inputs are each player's trailing mean under the
    cutoff (0 when the player has no history), never a realised target value.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import math
import subprocess
import sys
from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast

import polars as pl
from duckdb import Error as DuckDBError

from fpl.artifacts.prospective_points import (
    ArtifactFixtureInput,
    ArtifactPlayerInput,
    ContractIdentity,
    ForecastArtifactManifest,
    ForecastPlayerFixtureRow,
    ForecastTeamFixtureRow,
    GoalInvolvementFixture,
    GoalInvolvementForecast,
    LiveInputProvenance,
    ProspectivePointsArtifact,
    build_artifact_rows,
    write_artifact_atomic,
)
from fpl.availability import DATED_SUSPENSION_RULE, ban_end, cleared
from fpl.config import (
    config_dir,
    load_phase2_evaluation,
    load_phase3_evaluation,
    load_scoring_rules,
    repo_root,
)
from fpl.features.pit import AsOf, FeatureSource, PointInTimeView
from fpl.football_configuration import (
    INCUMBENT_TEAM_ENGINE,
    V3_TEAM_ENGINE,
    load_football_environment,
)
from fpl.ingest.player_registry import selectable_player_registry_sha256
from fpl.models.attacking_assists_baselines import AssistHistoryRow
from fpl.models.attacking_baselines import (
    PlayerHistoryRow,
    TargetRowProjection,
)
from fpl.models.attacking_baselines import (
    poisson_pmf as goal_poisson_pmf,
)
from fpl.models.attacking_v2 import _RosterEntry, mean_trailing_signal, season_signal_kind
from fpl.models.attacking_v3 import allocate_minutes_gated_rates
from fpl.models.bps_bonus import BpsSimConfig, fit_residual_model
from fpl.models.component_followup import Observation, Target
from fpl.models.defensive_contribution_v1 import DcHistoryRow
from fpl.models.gk_saves_v1 import GkSavesHistoryRow, GkSavesV1
from fpl.models.goal_involvement import fixture_low_counts, gameweek_probability
from fpl.models.minutes_shrinkage import (
    MINUTES_SHRINKAGE_ALPHA,
    MINUTES_SHRINKAGE_MIN_PRIOR_ROWS,
    shrink_minute_bins,
)
from fpl.models.player_components_production import (
    FrozenPlayerAdapter,
    GoalInvolvementConfig,
    load_component_config,
    load_event_config,
)
from fpl.models.player_engine_v3 import PlayerPredictionV3
from fpl.models.points_composition import (
    DEFAULT_MAX_POINTS_FULL,
    MEASURED_CONCEDED_EXPOSURE,
    BpsExactLookup,
    ComponentDistributions,
    ComposedPlayer,
    ExtraScoring,
    FixturePlayer,
    PointsLookup,
    compose_fixture_full_points,
    conditional_rate,
    representative_minutes,
)
from fpl.models.price_starter_prior import (
    INCUMBENT_APPEARANCE_THRESHOLD,
    apply_price_starter_prior,
)
from fpl.models.v3_production_adapter import (
    V3_PRODUCTION_CONFIG,
    V3PreparedRuntime,
    build_v3_runtime,
    load_v3_engine_config,
    predict_horizon_v3,
)
from fpl.storage.db import connect, default_db_path
from fpl.types import Position
from fpl.validate.freshness import FreshnessError, require_prospective_freshness
from fpl.validate.metrics import Distribution, poisson_pmf
from fpl.validate.minutes_baselines import MinuteBins, TargetRow
from fpl.validate.minutes_harness import _history_rows
from fpl.validate.points_harness import (
    TARGET_RULESET,
    PointsComponentSuite,
    default_component_suite,
)
from fpl.validate.points_harness_v3 import (
    DEFAULT_DRAWS,
    _fixture_seed,
    _residual_prediction,
)
from fpl.validate.prospective_player_history import (
    HISTORY_CONTRACT,
    canonical_provenance,
    history_provenance,
    load_player_history,
    residual_training_rows,
)

if TYPE_CHECKING:
    import duckdb

    from fpl.validate.baselines import TrailingGoalsAttackDefence

logger = logging.getLogger("fpl.jobs.prospective_points_v1")

# GW1 2026/27 deadline -- the default knowledge-time cutoff for a prospective GW1-onward forecast.
GW1_2026_27_DEADLINE = datetime.fromisoformat("2026-08-21T17:30:00+00:00")
DEFAULT_SEASON = "2026-27"
DEFAULT_GW_FROM = 1
DEFAULT_GW_TO = 5
BASE_SEED = 202627

_DISCLAIMER = (
    "DEVELOPMENT-ONLY: prospective full-points xP composed from unpromoted development-stage "
    "components. NOT a validated production forecast; it claims no historical lift. Point-in-time "
    "safe (versioned registry + schedule, kickoff_time < as_of), but validity is established "
    "prospectively as 2026/27 accrues, not here. Goals and assists are team-coupled/opponent-aware "
    "by default; appearance uses a season-boundary correction (prior-season "
    "nailed-ness blended in early season) yet cross-season appearance stays uncertain; promoted "
    "clubs use league-average team strength; no transfer rescaling; availability is a reported "
    "overlay."
)


def _git_head(repo: Path) -> str | None:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True, check=True
        )
        return result.stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None


def _git_worktree_clean(repo: Path) -> bool:
    try:
        result = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=all"],
            cwd=repo,
            capture_output=True,
            text=True,
            check=True,
        )
        return not result.stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return False


def _file_sha256(path: Path) -> str | None:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _expected_points(distribution: Distribution) -> float:
    return sum(index * mass for index, mass in enumerate(distribution))


@dataclass(frozen=True, slots=True)
class LiveBootstrapSnapshot:
    capture_id: str
    known_at: datetime
    payload_sha256: str
    data: dict[str, Any]


@dataclass(frozen=True, slots=True)
class LivePlayerMetadata:
    code: int
    web_name: str | None
    element_type: int
    team_id: int
    now_cost: int | None
    selected_by_percent: float | None
    status: str
    chance_of_playing: float | None
    news: str | None = None


def live_bootstrap_snapshot(
    con: duckdb.DuckDBPyConnection, season: str, as_of: datetime
) -> LiveBootstrapSnapshot:
    bind = chr(63)
    query = "SELECT c.capture_id, c.captured_at AS known_at, p.payload, p.sha256 "
    query += "FROM snapshot_payload AS p JOIN snapshot_capture AS c USING (capture_id) "
    query += f"WHERE p.endpoint = 'bootstrap-static' AND c.season = {bind} "
    query += f"AND c.captured_at <= {bind} "
    query += "ORDER BY c.captured_at DESC, c.capture_id DESC LIMIT 1"
    frame = con.execute(query, [season, as_of]).pl()
    return _bootstrap_snapshot_from_frame(frame, season=season, as_of=as_of)


def _bootstrap_snapshot_from_frame(
    frame: pl.DataFrame, *, season: str, as_of: datetime
) -> LiveBootstrapSnapshot:
    if frame.is_empty():
        raise ValueError(f"no bootstrap-static payload known by {as_of.isoformat()} for {season}")
    row = next(frame.iter_rows(named=True))
    payload = row["payload"]
    data = json.loads(payload) if isinstance(payload, str) else payload
    if not isinstance(data, dict):
        raise ValueError("bootstrap-static payload is not a JSON object")
    return LiveBootstrapSnapshot(
        capture_id=str(row["capture_id"]),
        known_at=cast(datetime, row["known_at"]),
        payload_sha256=str(row["sha256"]),
        data=data,
    )


def team_code_map_live(snapshot: LiveBootstrapSnapshot) -> dict[int, int]:
    """Season-scoped ``team_id -> team_code`` from the deadline-known bootstrap payload.

    The live snapshot loader does not populate ``stg_team``/``mart_dim_team`` for the live season,
    so the (season-scoped) team id to permanent ``team_code`` map is read from the selected
    ``bootstrap-static`` payload. ``team_code`` is the only cross-season club key
    ``trailing_goals_attack_defence`` accepts.
    """
    return {int(team["id"]): int(team["code"]) for team in snapshot.data["teams"]}


def player_metadata_live(snapshot: LiveBootstrapSnapshot) -> dict[int, LivePlayerMetadata]:
    """Deadline-known bootstrap metadata keyed by stable player ``code``.

    Nullable ownership and chance values stay nullable. Only V3 uses dated notices.
    """
    out: dict[int, LivePlayerMetadata] = {}
    for element in snapshot.data["elements"]:
        chance = element.get("chance_of_playing_next_round")
        selected = element.get("selected_by_percent")
        cost = element.get("now_cost")
        code = int(element["code"])
        if code in out:
            raise ValueError(f"bootstrap-static payload contains duplicate player code {code}")
        out[code] = LivePlayerMetadata(
            code=code,
            web_name=None if element.get("web_name") is None else str(element["web_name"]),
            element_type=int(element["element_type"]),
            team_id=int(element["team"]),
            now_cost=None if cost is None else int(cost),
            selected_by_percent=None if selected is None else float(selected),
            status=str(element.get("status", "a")),
            chance_of_playing=None if chance is None else float(chance),
            news=element.get("news"),
        )
    return out


def availability_multiplier(status: str, chance: float | None) -> float:
    """Transparent overlay weight in ``[0, 1]``: an explicit chance wins, else status decides."""
    if chance is not None:
        return max(0.0, min(1.0, chance / 100.0))
    if status == "a":
        return 1.0
    if status in {"i", "s", "u", "n"}:
        return 0.0
    return 0.5  # doubtful with no published percentage


def schedule_capture_ids(
    con: duckdb.DuckDBPyConnection,
    *,
    season: str,
    as_of: datetime,
    gw_from: int,
    gw_to: int,
) -> tuple[str, ...]:
    """Sorted capture ids of the schedule versions selected for this horizon."""
    rows = con.execute(
        """
        WITH ranked AS (
            SELECT season, fixture, gw, capture_id,
                   row_number() OVER (
                       PARTITION BY season, fixture
                       ORDER BY known_at DESC, capture_id DESC
                   ) AS version_rank
            FROM stg_live_fixture_version
            WHERE known_at <= ?
        )
        SELECT DISTINCT capture_id
        FROM ranked
        WHERE version_rank = 1 AND season = ? AND gw BETWEEN ? AND ?
        ORDER BY capture_id
        """,
        [as_of, season, gw_from, gw_to],
    ).fetchall()
    return tuple(str(row[0]) for row in rows)


def _trailing_frontier_season(con: duckdb.DuckDBPyConnection, as_of: datetime) -> str | None:
    """Latest archived season label with any player-fixture row before ``as_of``.

    The mart carries completed seasons only, so at a pre-deadline ``as_of`` this is exactly the
    "most recent completed season" of the owner's trailing-eligibility rule.
    """
    row = con.execute(
        "SELECT max(season) FROM mart_fact_player_fixture WHERE kickoff_time < ?", [as_of]
    ).fetchone()
    return None if row is None or row[0] is None else str(row[0])


def _trailing_row_eligible(
    *,
    season: str,
    row_team_code: int | None,
    code: int,
    frontier_season: str | None,
    current_club: Mapping[int, int],
) -> bool:
    """Owner rule (2026-08-17): a trailing row counts only if it is from the most recent
    archived season (any club) or was recorded at the player's CURRENT club.

    Older rows at a former club are dropped. Measured instance that forced the rule: a player
    whose only archive line is an ever-present season at a club he then left for two
    non-archive years read as a 0.93-ever-present nailed starter with a 22% creator share for
    his new (promoted) club -- stale in BOTH time and team. Such a player is a genuine cold
    start. Recent-season rows at a former club stay eligible (a summer mover keeps his measured
    share; the repository constant is that a player's share travels while the team scale does
    not).
    """
    if frontier_season is not None and season >= frontier_season:
        return True
    club = current_club.get(code)
    return club is not None and row_team_code == club


def trailing_ict(
    con: duckdb.DuckDBPyConnection,
    as_of: datetime,
    *,
    current_club: Mapping[int, int] | None = None,
    history: pl.DataFrame | None = None,
) -> dict[int, tuple[float, float]]:
    """``code -> (mean influence, mean creativity)`` over appeared history before ``as_of``.

    The BPS residual's ICT proxies for a *future* fixture: a player's own trailing mean, never a
    realised target value. Absent codes fall back to ``(0.0, 0.0)`` at the call site.

    With ``current_club`` (the prospective path), rows are first restricted by the
    trailing-eligibility rule (:func:`_trailing_row_eligible`). Without it (the frozen Phase 4
    EV backtest adapter), every row before ``as_of`` counts -- the semantics of the immutable
    2026-08-07 run, kept bit-identical.

    **Bit-reproducible by construction.** This previously read ``avg(influence)`` under a DuckDB
    ``GROUP BY``, which partitions across threads and sums the partials in completion order, so
    float addition's non-associativity makes the result depend on the thread count: measured on
    this archive, 628 of 1,777 codes returned a different exact value at 1 thread versus 8. That
    is the same failure the repository already measured for Polars ``group_by`` without
    ``maintain_order``, and every aggregation feeding a pre-registered evaluation must be immune
    to it -- the Phase 4 EV backtest consumes this map.

    The fix is a deterministic reduction rather than an ``ORDER BY``, which sorts the *output* of
    an aggregation and so cannot control the order the addends were combined in. Rows are pulled
    under a total order on ``(code, kickoff_time, season, fixture)`` -- ``(season, fixture)`` is
    unique within a code at this grain -- and summed with :func:`math.fsum`, which is correctly
    rounded and therefore returns the same value for any permutation of its input. The ordering
    and the exact summation are belt and braces on purpose: either alone would fix today's
    defect, and together the result stays reproducible even if one of them is later changed.

    Population and NULL semantics are unchanged: appeared-or-measured rows (``minutes`` not NULL)
    strictly before ``as_of``, with both ICT components measured. A NULL is skipped, never read as
    zero, and zero-minute rows with measured ICT still count -- identical to the previous filter.
    """
    rows: list[tuple[Any, ...]]
    if current_club is None:
        rows = [
            (code, influence, creativity, None, None)
            for code, influence, creativity in con.execute(
                """
                SELECT code, influence, creativity
                FROM mart_fact_player_fixture
                WHERE minutes IS NOT NULL AND kickoff_time < ?
                  AND influence IS NOT NULL AND creativity IS NOT NULL
                ORDER BY code, kickoff_time, season, fixture
                """,
                [as_of],
            ).fetchall()
        ]
        frontier = None
    else:
        frame = history if history is not None else load_player_history(con, as_of)
        rows = (
            frame.drop_nulls(["influence", "creativity"])
            .select("code", "influence", "creativity", "season", "team_code")
            .rows()
        )
        frontier = _trailing_frontier_season(con, as_of)

    influence_by_code: dict[int, list[float]] = defaultdict(list)
    creativity_by_code: dict[int, list[float]] = defaultdict(list)
    for code, influence, creativity, season, row_team_code in rows:
        player = int(code)
        if current_club is not None and not _trailing_row_eligible(
            season=str(season),
            row_team_code=None if row_team_code is None else int(row_team_code),
            code=player,
            frontier_season=frontier,
            current_club=current_club,
        ):
            continue
        influence_by_code[player].append(float(influence))
        creativity_by_code[player].append(float(creativity))

    return {
        code: (
            math.fsum(values) / len(values),
            math.fsum(creativity_by_code[code]) / len(values),
        )
        for code, values in influence_by_code.items()
    }


def last_team_code(
    con: duckdb.DuckDBPyConnection,
    as_of: datetime,
    *,
    current_club: Mapping[int, int] | None = None,
    history: pl.DataFrame | None = None,
) -> dict[int, int]:
    """``code -> team_code`` of the club a player last appeared for before ``as_of`` (transfer).

    With ``current_club`` (the prospective path) the reduction runs over eligible rows only
    (:func:`_trailing_row_eligible`), so a player whose every archived row is at a former club
    has no last club at all -- he is a cold start, not a transfer. Eligible rows arrive in a
    total ``(kickoff_time, season, fixture, code)`` order (the timestamp is ordered on but never
    fetched -- TIMESTAMPTZ -> Python goes through pytz, which is not a dependency), so the last
    eligible assignment per code wins.
    """
    if current_club is None:
        frame = con.execute(
            """
            WITH ranked AS (
                SELECT f.code, t.team_code,
                       row_number() OVER (PARTITION BY f.code ORDER BY f.kickoff_time DESC) AS rn
                FROM mart_fact_player_fixture AS f
                JOIN mart_dim_team AS t ON t.season = f.season AND t.team_id = f.team_id
                WHERE f.minutes IS NOT NULL AND f.kickoff_time < ?
            )
            SELECT code, team_code FROM ranked WHERE rn = 1
            """,
            [as_of],
        ).pl()
        return {int(r["code"]): int(r["team_code"]) for r in frame.iter_rows(named=True)}
    frame = history if history is not None else load_player_history(con, as_of)
    rows = frame.select("code", "team_code", "season").iter_rows()
    frontier = _trailing_frontier_season(con, as_of)
    last: dict[int, int] = {}
    for code, team_code, season in rows:
        player = int(code)
        if team_code is None:
            continue
        if not _trailing_row_eligible(
            season=str(season),
            row_team_code=int(team_code),
            code=player,
            frontier_season=frontier,
            current_club=current_club,
        ):
            continue
        last[player] = int(team_code)
    return last


# Minimum prior-season appearances for the long-window rate to be trusted over the model estimate.
_MIN_PRIOR_SEASON_ROWS = 10

# A prior season with fewer than this many appearances means the player was not available to
# the club (loaned abroad, injured out, out of the squad) -- not that he was benched in
# matches he could have played. The FPL registry keeps a zero-minute DNP row for every gameweek
# such a player was on a PL roster, so the observable signature is a near-zero appearance
# count over a FULL season of rows. Below 5 appearances (~13% of a 38-round season) the
# appearance rate cannot distinguish unavailability from fringe rotation -- its binomial
# standard error exceeds its mean -- so the season carries no nailed-ness information at all.
# Carrying that ~0.0 rate into the season-boundary blend reads "benched all season" and
# halves a returning starter's P(play) in-season (measured: N.Jackson 2026-27, 38 zero-minute
# 2025-26 rows on loan at Bayern -> P(play) ~0.45 in November against a ~0.90 trailing-5
# estimate). Such a season carries no appearance prior: the player's recent evidence stands
# on its own. Rotation priors at >= 5 appearances (measured 2026-27: 7-22 appearance seasons
# reading 0.18-0.58) stay -- their rates are honest partial-season evidence, and their
# in-season drag is the stale blend WEIGHT (the rostered-decay repair), not the prior.
# Measured candidate counts behind the chosen bound (2026-27 registry at the GW11-deadline
# cutoff, raw pre-rule map of 865 entries): ==0 apps drops 310 (4 current starters
# released); <2 -> 343 (4); <3 -> 357 (4); <4 -> 377 (5); <5 -> 387 (7); <6 -> 396 (7);
# <8 -> 422 (9). The named unavailability cases (Jackson 0, Trafford 4, Pinnock 4,
# Colwill 3, Benitez 1, Maddison 3, Enciso/Rushworth/Vuskovic/Penders/Gelhardt 0) are all
# covered at k=5; Kinsky (7 apps) is deliberately not. Full table and scope coverage in
# docs/prospective-live-data-plumbing-2026-11-21.md.
_PRIOR_SEASON_MIN_APPEARANCES = 5


def prior_season_appearance_rate(
    con: duckdb.DuckDBPyConnection,
    as_of: datetime,
    *,
    current_club: Mapping[int, int] | None = None,
    history: pl.DataFrame | None = None,
    frontier_season: str | None = None,
    unavailable_prior_min_appearances: int | None = None,
) -> dict[int, tuple[float, int]]:
    """``code -> (appearance rate, n)`` over the player's most-recent completed season before as_of.

    The season-boundary appearance fix. A prediction at a season-start deadline has a trailing
    window that is the END of the prior season -- the least representative phase (measured: nailed
    players fall from ~0.876 appearance in Aug-Nov to ~0.804 in May, dead-rubber rotation). The full
    prior-season appearance rate ``P(minutes >= 1)`` is the boundary-robust nailed-ness signal
    (measured: it predicts next-season GW1-6 appearance better than the last-five rows). Point in
    time: only ``kickoff_time < as_of``; the "most recent season" is per ``code``.

    With ``current_club`` (the prospective path), "most recent season" is the most recent
    season with an ELIGIBLE row (:func:`_trailing_row_eligible`) -- a player whose only history
    is stale and at a former club has no trusted prior-season rate at all and is absent from the
    map (the caller's zero-history route), rather than carrying a two-seasons-old rate. A
    caller-supplied ``history`` frame (columns ``code``/``season``/``minutes``/``team_code``,
    already cutoff-filtered) replaces the mart query -- the archive replay path, which must
    restrict the frame to seasons the LIVE path would hold archived (strictly before the target
    season) to reproduce the live semantics on a mart that already contains the target season.

    ``unavailable_prior_min_appearances`` is an OPT-IN availability rule and is ``None`` by
    default: every default call -- the frozen Phase 4 EV backtest adapter,
    ``current_minutes_control_cache``, the replay adapters -- keeps the exact pre-branch
    semantics on every path (a full-season zero-appearance player carries ``(0.0, 38)``, not an
    absence). When a caller passes a bound, a prior season with fewer than that many
    appearances over its roster rows (loaned abroad, out all season) carries NO appearance
    prior on the ``current_club`` path: a ~0.0 rate there is the signature of unavailability,
    not of benching, and blending it into an in-season target halves a returning starter's
    P(play) (the measured Jackson defect). Rows that do exist stay NULL-safe and are never
    zero-filled; the rule never applies to the unfiltered ``current_club=None`` path.
    """
    if current_club is None:
        frame = con.execute(
            """
            WITH elig AS (
                SELECT code, season,
                       CASE WHEN minutes >= 1 THEN 1.0 ELSE 0.0 END AS played
                FROM mart_fact_player_fixture
                WHERE minutes IS NOT NULL AND kickoff_time < ?
            ),
            latest AS (SELECT code, max(season) AS season FROM elig GROUP BY code)
            SELECT e.code, avg(e.played) AS rate, count(*) AS n
            FROM elig AS e
            JOIN latest AS l ON l.code = e.code AND l.season = e.season
            GROUP BY e.code
            """,
            [as_of],
        ).pl()
        return {
            int(r["code"]): (float(r["rate"]), int(r["n"])) for r in frame.iter_rows(named=True)
        }
    if history is not None:
        rows: list[tuple[Any, ...]] = (
            history.drop_nulls(["minutes"])
            .sort(["kickoff_time", "season", "fixture", "code"], maintain_order=True)
            .select(
                "code",
                "season",
                (pl.col("minutes") >= 1).cast(pl.Float64).alias("played"),
                "team_code",
            )
            .rows()
        )
    else:
        rows = con.execute(
            """
            SELECT f.code, f.season,
                   CASE WHEN f.minutes >= 1 THEN 1.0 ELSE 0.0 END AS played,
                   t.team_code
            FROM mart_fact_player_fixture AS f
            LEFT JOIN mart_dim_team AS t ON t.season = f.season AND t.team_id = f.team_id
            WHERE f.minutes IS NOT NULL AND f.kickoff_time < ?
            ORDER BY f.kickoff_time, f.season, f.fixture, f.code
            """,
            [as_of],
        ).fetchall()
    frontier = (
        frontier_season if frontier_season is not None else _trailing_frontier_season(con, as_of)
    )
    latest_season: dict[int, str] = {}
    played_by_code: dict[int, list[float]] = defaultdict(list)
    for code, season, played, row_team_code in rows:
        player = int(code)
        if not _trailing_row_eligible(
            season=str(season),
            row_team_code=None if row_team_code is None else int(row_team_code),
            code=player,
            frontier_season=frontier,
            current_club=current_club,
        ):
            continue
        if str(season) > latest_season.get(player, ""):
            latest_season[player] = str(season)
            played_by_code[player] = []
        elif str(season) < latest_season.get(player, ""):
            continue
        played_by_code[player].append(float(played))
    return {
        code: (math.fsum(values) / len(values), len(values))
        for code, values in played_by_code.items()
        # The opt-in not-available-to-the-club rule (``unavailable_prior_min_appearances``):
        # a season of registry rows with fewer than the bound's appearances is an absence,
        # not a benching. Without this the Jackson pattern -- 38 zero-minute rows,
        # n = 38 >= _MIN_PRIOR_SEASON_ROWS -- hands the boundary blend a 0.0 "nailed-ness"
        # rate. ``None`` (the default, and every frozen-reference caller's form) keeps the
        # exact pre-branch map.
        if values
        and (
            unavailable_prior_min_appearances is None
            or math.fsum(values) >= unavailable_prior_min_appearances
        )
    }


# Minimum trailing rows for the equal-weighted recent estimate to be used over the fitted model.
_MIN_TRAILING5_ROWS = 3


def trailing5_minute_bins(
    con: duckdb.DuckDBPyConnection,
    as_of: datetime,
    bins: MinuteBins,
    *,
    window: int = 5,
    alpha: float = MINUTES_SHRINKAGE_ALPHA,
    current_club: Mapping[int, int] | None = None,
    history: pl.DataFrame | None = None,
    frontier_season: str | None = None,
) -> dict[int, tuple[tuple[float, float, float, float], int]]:
    """``code -> (shrunk minute-bin distribution, n)`` over the most recent ``window`` rows.

    The recent appearance estimate as a *plain average of the last five matches* -- no recency
    weight. Measured against three historical season boundaries, equal-weighting the trailing five
    predicts next-season GW1-6 appearance strictly better than a recency-weighted window (overall
    MAE 0.223 vs 0.234; goalkeepers 0.181 vs 0.195): at a season boundary the most recent match is
    the dead-rubber final gameweek, where nailed starters are rested (measured: start rate falls
    from ~0.95 to 0.73, with 21% not playing), so weighting it heaviest is exactly wrong. The
    boundary blend with the prior-season rate (:func:`season_boundary_minutes`) then lifts a nailed
    starter the contaminated window still under-rates. Point in time: only ``kickoff_time < as_of``,
    most-recent ``window`` rows per ``code``, equal weight.

    The equal-weighted counts are then shrunk by
    :func:`fpl.models.minutes_shrinkage.shrink_minute_bins`, because ``counts / n`` over five rows
    takes only six values and is over-confident at both ends -- it is the composer's dominant
    source of under-dispersion. Both priors the estimator needs are built here from the *same*
    ``kickoff_time < as_of`` history, per position, so nothing about the shrinkage reaches forward
    in time. ``alpha = 0.0`` returns the unshrunk counts.

    A player's position is taken from his own most recent historical row rather than from a
    dimension table: position is season-scoped in the same way team membership is, and the
    dimension records only where a player finished.

    With ``current_club`` (the prospective path), rows are restricted by the trailing-eligibility
    rule (:func:`_trailing_row_eligible`) before the window is taken -- a stale former-club
    sequence cannot be a player's "last five". The shrinkage priors are built from the same
    eligible population. Without it, the query and window are exactly the frozen legacy ones.

    ``frontier_season`` overrides the eligibility frontier (the "most recent archived season"
    label). The live path derives it from the mart, whose latest season is a completed one, but
    an archive replay mart contains the in-progress target season -- so a replay caller passes
    the latest season strictly BEFORE its target to reproduce the live semantics exactly.
    """
    if current_club is None:
        frame = con.execute(
            """
            SELECT code, position, minutes
            FROM mart_fact_player_fixture
            WHERE minutes IS NOT NULL AND kickoff_time < ?
            ORDER BY code, kickoff_time, fixture
            """,
            [as_of],
        ).pl()
        frontier = None
    else:
        frame = history if history is not None else load_player_history(con, as_of)
        frame = frame.sort(["code", "kickoff_time", "season", "fixture"])
        frontier = (
            frontier_season
            if frontier_season is not None
            else _trailing_frontier_season(con, as_of)
        )
    n_bins = bins.n_bins()
    by_code: dict[int, list[int]] = defaultdict(list)
    position_of: dict[int, str] = {}
    for r in frame.iter_rows(named=True):
        code = int(r["code"])
        if current_club is not None and not _trailing_row_eligible(
            season=str(r["season"]),
            row_team_code=(None if r["team_code"] is None else int(r["team_code"])),
            code=code,
            frontier_season=frontier,
            current_club=current_club,
        ):
            continue
        by_code[code].append(bins.index_of(int(r["minutes"])))
        position_of[code] = str(r["position"])

    # Both priors, point in time, over every historical row that has a usable window of its own.
    # A row lands in the "out of the side" population when its window holds no appearance at all,
    # and in the in-squad population otherwise; the two are disjoint by construction, which is
    # what makes the in-squad prior the right shrinkage target for the in-squad regime.
    in_squad: defaultdict[str, list[float]] = defaultdict(lambda: [0.0] * n_bins)
    out_of_side: defaultdict[str, list[float]] = defaultdict(lambda: [0.0] * n_bins)
    pooled_in = [0.0] * n_bins
    pooled_out = [0.0] * n_bins
    for code, sequence in by_code.items():
        position = position_of[code]
        for index, target_bin in enumerate(sequence):
            past = sequence[max(0, index - window) : index]
            if len(past) < _MIN_TRAILING5_ROWS:
                continue
            absent = all(b == 0 for b in past)
            bucket = out_of_side if absent else in_squad
            pooled = pooled_out if absent else pooled_in
            bucket[position][target_bin] += 1.0
            pooled[target_bin] += 1.0

    def normalise(counts: list[float], fallback: tuple[float, ...]) -> tuple[float, ...]:
        total = sum(counts)
        if total < MINUTES_SHRINKAGE_MIN_PRIOR_ROWS:
            return fallback
        return tuple(c / total for c in counts)

    uniform = tuple(1.0 / n_bins for _ in range(n_bins))
    pooled_in_prior = normalise(pooled_in, uniform)
    pooled_out_prior = normalise(pooled_out, uniform)

    out: dict[int, tuple[tuple[float, float, float, float], int]] = {}
    for code, sequence in by_code.items():
        recent = sequence[-window:]
        counts = [0.0] * n_bins
        for b in recent:
            counts[b] += 1.0
        position = position_of[code]
        dist = shrink_minute_bins(
            counts,
            len(recent),
            in_squad_prior=normalise(in_squad[position], pooled_in_prior),
            out_of_side_profile=normalise(out_of_side[position], pooled_out_prior),
            alpha=alpha,
        )
        out[code] = (cast(tuple[float, float, float, float], dist), len(recent))
    return out


def _season_boundary_long_weight(month: int) -> float:
    """Weight on the long (prior-season) appearance rate vs the recent estimate, by month.

    The trailing window only straddles the summer break for early-season targets, so the long-window
    correction is applied there and fades to zero in-season (where the recent estimate is reliable).
    Grounded in the measured phase effect (Aug-Nov fullest, May worst) and the measured blend that
    best predicts a next-season opener (~0.7 long + 0.3 recent).
    """
    if month in (8, 9):
        return 0.7
    if month in (10, 11):
        return 0.5
    return 0.0


def _blend_appearance(
    minutes: tuple[float, float, float, float], *, p_play: float
) -> tuple[float, float, float, float]:
    """Rescale a 4-bin minutes distribution to ``p_play``, preserving the when-playing shape.

    The freed/added mass is redistributed across the playing bins in the distribution's own
    proportions, so appearance probability changes without inventing a minute shape. Shared
    by the calendar-boundary and rostered-decay blends; the arithmetic (and therefore the
    bits) of each existing caller's output is unchanged.
    """
    p1, p2, p3 = minutes[1], minutes[2], minutes[3]
    play_model = p1 + p2 + p3
    if play_model <= 1e-12:
        # The model gives no when-playing shape; default a re-confirmed starter toward a full match.
        return (1.0 - p_play, 0.0, p_play * 0.15, p_play * 0.85)
    scale = p_play / play_model
    return (1.0 - p_play, p1 * scale, p2 * scale, p3 * scale)


def season_boundary_minutes(
    minutes: tuple[float, float, float, float],
    *,
    prior_rate: float | None,
    prior_n: int,
    target_month: int,
) -> tuple[float, float, float, float]:
    """Reshape a 4-bin minutes distribution so appearance probability reflects nailed-ness at a
    season boundary, preserving the model's conditional (when-playing) minute shape.

    ``p_play`` is blended ``w * prior_rate + (1 - w) * recent`` (``w`` from
    :func:`_season_boundary_long_weight`, ``recent = 1 - p0`` of the passed distribution); the
    freed/added mass is redistributed across the playing bins in that distribution's own
    proportions, so a nailed starter rested in dead rubbers regains his appearance points AND his
    coupled goal share without inventing a minute shape. Availability is NOT applied here (it stays
    the separate reported overlay, never double-counted).
    """
    weight = _season_boundary_long_weight(target_month)
    if prior_rate is None or prior_n < _MIN_PRIOR_SEASON_ROWS or weight <= 0.0:
        return minutes
    p_play = max(0.0, min(1.0, weight * prior_rate + (1.0 - weight) * (1.0 - minutes[0])))
    return _blend_appearance(minutes, p_play=p_play)


# The rostered-decay anchor: the measured season-boundary blend weight at n = 0 (~0.7 long +
# 0.3 recent predicts a next-season opener best). Selected on the training boundaries of
# config/appearance_decay_evaluation.yaml; see docs/appearance-rostered-decay-preregistration.md.
ROSTERED_DECAY_ANCHOR = 0.7
# The decay constant c shipped with the ``rostered_decay`` appearance mode, selected by the
# contract's single pre-registered evaluation (results/appearance_decay_evaluation_v1.json,
# run at git 51b1a2c: training pooled mean log loss 0.43478 at c=1 vs the calendar 0.47754;
# held-out 2025-26 0.43697 vs 0.48159, -9.29% relative, every phase improving, benched-prior
# subpopulation -11.8%; all three default-switch gates passed). Do not retune against its
# held-out season.
ROSTERED_DECAY_C: float | None = 1.0


def rostered_decay_weight(rostered_gws: int, *, c: float) -> float:
    """``0.7 * c / (c + n)``: the long-rate weight as a function of current-season rostered GWs.

    Keeps the measured ``n = 0`` boundary anchor (0.7 -- returned exactly, so the boundary
    blend's bits equal the shipped ``seasonal`` behaviour) and fades the stale
    prior-season rate as current-season rostered evidence accrues -- the calendar-month
    alternative (0.7 Aug/Sep, 0.5 Oct/Nov, 0 from December) keys on the target's month
    while the prior it blends never updates in-season (the archive mart's latest season
    is fixed during a live season).
    """
    n = max(0, rostered_gws)
    if n == 0:
        return ROSTERED_DECAY_ANCHOR
    return ROSTERED_DECAY_ANCHOR * c / (c + n)


def rostered_decay_minutes(
    minutes: tuple[float, float, float, float],
    *,
    prior_rate: float | None,
    prior_n: int,
    rostered_gws: int,
    decay_c: float,
) -> tuple[float, float, float, float]:
    """The rostered-decay sibling of :func:`season_boundary_minutes`.

    ``p_play`` is blended ``w(n) * prior_rate + (1 - w(n)) * recent`` with
    ``w(n) = 0.7 * c / (c + n)`` (:func:`rostered_decay_weight`) and ``n`` the number of
    current-season rostered gameweeks before the cutoff; the when-playing minute shape is
    preserved by the same redistribution. The same trust rules apply: no prior-season rate,
    too few prior rows, or a zero decay weight leaves the passed distribution untouched.
    """
    if prior_rate is None or prior_n < _MIN_PRIOR_SEASON_ROWS:
        return minutes
    weight = rostered_decay_weight(rostered_gws, c=decay_c)
    if weight <= 0.0:
        return minutes
    p_recent = 1.0 - minutes[0]
    p_play = max(0.0, min(1.0, weight * prior_rate + (1.0 - weight) * p_recent))
    return _blend_appearance(minutes, p_play=p_play)


def appeared_attack_signals(
    con: duckdb.DuckDBPyConnection,
    as_of: datetime,
    *,
    kind: str,
    current_club: Mapping[int, int] | None = None,
    history: pl.DataFrame | None = None,
) -> tuple[dict[int, list[tuple[float, float | None, float | None]]], float]:
    """Trailing attacking-signal history for the team-coupled (V3) goals allocation.

    Returns ``{code: [(kickoff_epoch, expected_goals, threat), ...]}`` over APPEARED prior rows
    (``minutes > 0``, ``kickoff_time < as_of``, chronological) and the pooled mean of the chosen
    ``kind`` signal (the cold-start share fill). NULL signal values are preserved as ``None`` (never
    zero-filled). Mirrors Candidate V3's appeared-signal construction so the share primitive is the
    committed one. With ``current_club`` (the prospective path), rows are restricted by the
    trailing-eligibility rule (:func:`_trailing_row_eligible`), and the pooled fill mean is over
    that eligible population too. Without it, the query is exactly the frozen legacy one.
    """
    if current_club is None:
        frame = con.execute(
            """
            SELECT season, gw, fixture,
                   strftime(
                       CAST(kickoff_time AS TIMESTAMPTZ), '%Y-%m-%dT%H:%M:%SZ'
                   ) AS kickoff_time,
                   code, expected_goals, threat
            FROM mart_fact_player_fixture
            WHERE minutes IS NOT NULL AND minutes > 0
              AND CAST(kickoff_time AS TIMESTAMPTZ) < ?
            ORDER BY CAST(kickoff_time AS TIMESTAMPTZ), season, fixture, code
            """,
            [as_of],
        ).pl()
        frontier = None
    else:
        frame = history if history is not None else load_player_history(con, as_of)
        frame = frame.filter(pl.col("minutes") > 0).with_columns(
            pl.col("kickoff_time").dt.convert_time_zone("UTC").dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        )
        frontier = _trailing_frontier_season(con, as_of)
    if not frame.is_empty():
        frame = frame.sort(["kickoff_time", "season", "fixture", "code"], maintain_order=True)
    appeared: dict[int, list[tuple[float, float | None, float | None]]] = {}
    sig_sum = 0.0
    sig_n = 0
    for r in frame.iter_rows(named=True):
        k_ts = datetime.fromisoformat(str(r["kickoff_time"]).replace("Z", "+00:00"))
        epoch = float(k_ts.timestamp())
        code = int(r["code"])
        if current_club is not None and not _trailing_row_eligible(
            season=str(r["season"]),
            row_team_code=(None if r["team_code"] is None else int(r["team_code"])),
            code=code,
            frontier_season=frontier,
            current_club=current_club,
        ):
            continue
        xg = None if r["expected_goals"] is None else float(r["expected_goals"])
        threat = None if r["threat"] is None else float(r["threat"])
        appeared.setdefault(code, []).append((epoch, xg, threat))
        value = xg if kind == "expected_goals" else threat
        if value is not None:
            sig_sum += value
            sig_n += 1
    pos_signal_mean = (sig_sum / sig_n) if sig_n > 0 else 0.0
    return appeared, pos_signal_mean


def resolve_share_signal_kind(season: str, xg_covered: frozenset[str], mode: str) -> str:
    """The team-share signal for the coupled goals path: ``expected_goals`` or ``threat``.

    ``mode='xg'``/``'threat'`` force it. ``mode='auto'`` uses xG for an xG-era target season -- one
    in the frozen ``xg_covered_seasons`` OR a future season after the latest covered one -- because
    a future season's trailing rows come from xG-covered seasons and FPL ``expected_goals`` embeds
    penalty xG, so an xG-share captures both chance quality and the penalty-taker premium (which the
    archive cannot separate from open-play goals) on one scale. It falls back to the frozen
    per-season rule (threat) only for a genuinely pre-xG season. Kept per season (never per player):
    xG and threat are different scales and must not be mixed within one club roster.
    """
    if mode == "xg":
        return "expected_goals"
    if mode == "threat":
        return "threat"
    if season in xg_covered or (xg_covered and season > max(xg_covered)):
        return "expected_goals"
    return season_signal_kind(season, xg_covered)


def resolve_assist_signal_kind(season: str, xg_covered: frozenset[str], mode: str) -> str:
    """The assist-share signal: ``expected_assists`` (xA) in the xG era else ``creativity``.

    The assist analogue of :func:`resolve_share_signal_kind` (xA is co-measured with xG; creativity
    is the all-season fallback and the measured attacking signal for defenders). ``mode`` maps the
    goals share-signal flag onto assists: ``xg`` -> xA, ``threat`` -> creativity, ``auto`` -> xA for
    an xG-era target season.
    """
    if mode == "xg":
        return "expected_assists"
    if mode == "threat":
        return "creativity"
    if season in xg_covered or (xg_covered and season > max(xg_covered)):
        return "expected_assists"
    return "expected_assists" if season in xg_covered else "creativity"


def appeared_assist_signals(
    con: duckdb.DuckDBPyConnection,
    as_of: datetime,
    *,
    kind: str,
    current_club: Mapping[int, int] | None = None,
    history: pl.DataFrame | None = None,
) -> tuple[dict[int, list[tuple[float, float | None, float | None]]], float]:
    """Trailing assist-signal history for the team-coupled assists allocation.

    Returns ``{code: [(kickoff_epoch, expected_assists, creativity), ...]}`` over APPEARED prior
    rows and the pooled mean of the chosen ``kind`` (``expected_assists`` or ``creativity``; the
    cold-start share fill). Packed in the same (measured, fallback) slot order as
    :func:`appeared_attack_signals` so :func:`mean_trailing_signal` is reused for the window.
    NULL values are preserved (never zero-filled). With ``current_club`` (the prospective path),
    rows are restricted by the trailing-eligibility rule
    (:func:`_trailing_row_eligible`), and the pooled fill mean is over that eligible population.
    Without it, the query is exactly the frozen legacy one.
    """
    if current_club is None:
        frame = con.execute(
            """
            SELECT season, gw, fixture,
                   strftime(
                       CAST(kickoff_time AS TIMESTAMPTZ), '%Y-%m-%dT%H:%M:%SZ'
                   ) AS kickoff_time,
                   code, expected_assists, creativity
            FROM mart_fact_player_fixture
            WHERE minutes IS NOT NULL AND minutes > 0
              AND CAST(kickoff_time AS TIMESTAMPTZ) < ?
            ORDER BY CAST(kickoff_time AS TIMESTAMPTZ), season, fixture, code
            """,
            [as_of],
        ).pl()
        frontier = None
    else:
        frame = history if history is not None else load_player_history(con, as_of)
        frame = frame.filter(pl.col("minutes") > 0).with_columns(
            pl.col("kickoff_time").dt.convert_time_zone("UTC").dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        )
        frontier = _trailing_frontier_season(con, as_of)
    if not frame.is_empty():
        frame = frame.sort(["kickoff_time", "season", "fixture", "code"], maintain_order=True)
    appeared: dict[int, list[tuple[float, float | None, float | None]]] = {}
    sig_sum = 0.0
    sig_n = 0
    for r in frame.iter_rows(named=True):
        k_ts = datetime.fromisoformat(str(r["kickoff_time"]).replace("Z", "+00:00"))
        epoch = float(k_ts.timestamp())
        code = int(r["code"])
        if current_club is not None and not _trailing_row_eligible(
            season=str(r["season"]),
            row_team_code=(None if r["team_code"] is None else int(r["team_code"])),
            code=code,
            frontier_season=frontier,
            current_club=current_club,
        ):
            continue
        xa = None if r["expected_assists"] is None else float(r["expected_assists"])
        creativity = None if r["creativity"] is None else float(r["creativity"])
        appeared.setdefault(code, []).append((epoch, xa, creativity))
        value = xa if kind == "expected_assists" else creativity
        if value is not None:
            sig_sum += value
            sig_n += 1
    pos_signal_mean = (sig_sum / sig_n) if sig_n > 0 else 0.0
    return appeared, pos_signal_mean


def league_assist_rate(
    con: duckdb.DuckDBPyConnection, as_of: datetime, *, history: pl.DataFrame | None = None
) -> float:
    """Fold-local ``sum(assists) / sum(goals)`` over history before ``as_of`` (measured ~0.90).

    Team assists scale with team goals: a team's assisted-goal expectation is
    ``lambda_team * assist_rate``. Measured stable across seasons (0.89-0.94). Point in time
    (``kickoff_time < as_of``); a degenerate empty/zero-goal window falls back to 0.90.
    """
    if history is not None:
        measured = history.drop_nulls(["assists", "goals_scored"])
        goals = measured["goals_scored"].sum()
        return (
            max(0.0, min(2.0, float(measured["assists"].sum()) / float(goals))) if goals else 0.90
        )
    row = con.execute(
        """
        SELECT sum(assists) AS a, sum(goals_scored) AS g
        FROM mart_fact_player_fixture
        WHERE minutes IS NOT NULL AND CAST(kickoff_time AS TIMESTAMPTZ) < ?
        """,
        [as_of],
    ).fetchone()
    if row is None or row[0] is None or row[1] in (None, 0):
        return 0.90
    return max(0.0, min(2.0, float(row[0]) / float(row[1])))


def live_finalized_team_match_rows(con: duckdb.DuckDBPyConnection, as_of: datetime) -> pl.DataFrame:
    """Finalized current-season team sides for Stage A training (official scores only).

    The archive ``mart_fact_team_match`` covers completed seasons only (``sources.yaml``
    archive seasons end at 2025-26), so during a live season the incumbent Stage A fit
    otherwise never sees a current-season match: its ratings, venue means and league
    conceded average are frozen at the summer rebuild. This restores the semantics the
    frozen historical evaluation used -- every match kicked off and known before the
    cutoff is visible -- from the *same source the team-outcome ledger attaches*: the
    versioned live fixtures' final official home/away scores.

    Point-in-time and identity discipline (mirrors ``fpl.storage.outcomes`` exactly):

    * latest fixture version per ``(season, fixture)`` with ``known_at <= as_of``;
    * ``kickoff_time < as_of`` and ``finished IS TRUE`` with BOTH scores non-NULL --
      a finished fixture without official scores is excluded, never zero-filled;
    * ``(season, team_id) -> team_code`` resolved through ``stg_live_team_version``
      (latest version known by ``as_of``) on both sides, inner join: a side whose club
      cannot resolve carries no cross-season identity and cannot train the model;
    * ``team_xg``/``team_xgc`` stay NULL (the live fixtures payload carries no xG; a
      zero there would be a measurement claim nobody made) -- the incumbent
      ``trailing_goals_attack_defence`` measures goals anyway;
    * no duplicate keys against the archive: a ``(season, fixture)`` the archive mart
      already carries is excluded, so a reload after an archive refresh cannot
      double-count a match.

    A database without the live staging tables (a raw test database, an archive-only
    copy) has no current-season evidence by definition and gets an empty frame -- exactly
    the archive-only behaviour such databases always had.
    """
    from fpl.storage.db import table_exists

    if not (
        table_exists(con, "stg_live_fixture_version") and table_exists(con, "stg_live_team_version")
    ):
        return pl.DataFrame(
            schema={
                "season": pl.String,
                "gw": pl.Int32,
                "fixture": pl.Int32,
                "was_home": pl.Boolean,
                "team_code": pl.Int32,
                "opponent_team_code": pl.Int32,
                "goals_for": pl.Int32,
                "goals_against": pl.Int32,
                "team_xg": pl.Float64,
                "team_xgc": pl.Float64,
                "fdr": pl.Int32,
                "kickoff_time": pl.Datetime(time_zone="UTC"),
            }
        )
    return con.execute(
        """
        WITH latest_fixture AS (
            SELECT * EXCLUDE (version_rank)
            FROM (
                SELECT *, row_number() OVER (
                    PARTITION BY season, fixture
                    ORDER BY known_at DESC, capture_id DESC
                ) AS version_rank
                FROM stg_live_fixture_version
                WHERE known_at <= ?
            )
            WHERE version_rank = 1
        ),
        latest_team AS (
            SELECT season, team_id, team_code
            FROM (
                SELECT season, team_id, team_code, row_number() OVER (
                    PARTITION BY season, team_id
                    ORDER BY known_at DESC, capture_id DESC
                ) AS version_rank
                FROM stg_live_team_version
                WHERE known_at <= ?
            )
            WHERE version_rank = 1
        ),
        sides AS (
            SELECT season, gw, fixture, CAST(kickoff_time AS TIMESTAMPTZ) AS kickoff_time,
                   TRUE AS was_home, finished,
                   team_h AS team_id, team_a AS opponent_team_id,
                   team_h_score AS goals_for, team_a_score AS goals_against,
                   team_h_difficulty AS fdr
            FROM latest_fixture
            UNION ALL
            SELECT season, gw, fixture, CAST(kickoff_time AS TIMESTAMPTZ) AS kickoff_time,
                   FALSE AS was_home, finished,
                   team_a AS team_id, team_h AS opponent_team_id,
                   team_a_score AS goals_for, team_h_score AS goals_against,
                   team_a_difficulty AS fdr
            FROM latest_fixture
        )
        SELECT s.season, s.gw, s.fixture, s.was_home,
               club.team_code AS team_code,
               opponent.team_code AS opponent_team_code,
               s.goals_for, s.goals_against,
               CAST(NULL AS DOUBLE) AS team_xg,
               CAST(NULL AS DOUBLE) AS team_xgc,
               s.fdr,
               s.kickoff_time
        FROM sides AS s
        JOIN latest_team AS club
          ON club.season = s.season AND club.team_id = s.team_id
        JOIN latest_team AS opponent
          ON opponent.season = s.season AND opponent.team_id = s.opponent_team_id
        WHERE CAST(s.kickoff_time AS TIMESTAMPTZ) < ?
          AND s.finished IS TRUE
          AND s.goals_for IS NOT NULL AND s.goals_against IS NOT NULL
          AND s.gw IS NOT NULL
          AND NOT EXISTS (
              SELECT 1 FROM mart_fact_team_match AS m
              WHERE m.season = s.season AND m.fixture = s.fixture
          )
        ORDER BY s.kickoff_time, s.season, s.fixture, club.team_code, opponent.team_code
        """,
        [as_of, as_of, as_of],
    ).pl()


def prospective_team_scored(
    con: duckdb.DuckDBPyConnection,
    *,
    season: str,
    as_of: datetime,
    team_map: dict[int, int],
    schedule: pl.DataFrame,
    model: TrailingGoalsAttackDefence | None = None,
    include_live_current_season: bool = True,
) -> tuple[dict[tuple[int, int], Distribution], float]:
    """Fit ``trailing_goals_attack_defence`` on history < ``as_of`` and predict each team's scored
    goals for every scheduled fixture in ``schedule``.

    Returns ``{(fixture, team_code): scored-goals distribution}`` and the league mean goals conceded
    (the explicit fallback). A player's team-conceded distribution is the OPPONENT's entry.

    Pass a caller-owned ``model`` to keep a handle on the fitted Stage A model after the call (the
    prospective job does this to read its ``known_team_codes()`` and flag league-average inputs);
    the default fits an internal instance, leaving every other caller's behaviour unchanged.

    The training frame is the archive ``mart_fact_team_match`` UNION the finalized
    current-season team sides from the versioned live fixtures
    (:func:`live_finalized_team_match_rows`) -- without them a live-season fit is frozen
    at the summer archive refresh. ``include_live_current_season=False`` pins the
    archive-only frame the frozen Phase 4 EV backtest adapter consumed, independent of
    any live capture state: its immutable run's semantics stay explicit rather than
    resting on the loaders never back-filling a historical season.
    """
    from fpl.validate.baselines import TrailingGoalsAttackDefence, TrainingWindow

    select = """
        m.season, m.gw, m.fixture, m.was_home,
        club.team_code AS team_code,
        opponent.team_code AS opponent_team_code,
        m.goals_for, m.goals_against, m.team_xg, m.team_xgc, m.fdr,
        CAST(m.kickoff_time AS TIMESTAMPTZ) AS kickoff_time
    """
    join = """
        FROM mart_fact_team_match AS m
        JOIN mart_dim_team AS club
          ON club.season = m.season AND club.team_id = m.team_id
        JOIN mart_dim_team AS opponent
          ON opponent.season = m.season AND opponent.team_id = m.opponent_team_id
    """
    order_by = (
        "ORDER BY CAST(m.kickoff_time AS TIMESTAMPTZ), m.season, m.fixture, "
        "club.team_code, opponent.team_code"
    )
    window_frame = con.execute(
        f"SELECT {select} {join} WHERE CAST(m.kickoff_time AS TIMESTAMPTZ) < ? {order_by}",
        [as_of],
    ).pl()
    if include_live_current_season:
        live_frame = live_finalized_team_match_rows(con, as_of)
        if not live_frame.is_empty():
            window_frame = pl.concat([window_frame, live_frame], how="vertical").sort(
                ["kickoff_time", "season", "fixture", "team_code", "opponent_team_code"],
                maintain_order=True,
            )
            logger.info(
                "stage A training frame: %d archive + %d finalized live current-season team sides",
                window_frame.height - live_frame.height,
                live_frame.height,
            )
    league_conceded = 1.4
    if not window_frame.is_empty():
        conceded = window_frame["goals_against"].drop_nulls()
        if conceded.len():
            value = conceded.mean()
            if isinstance(value, (int, float)):
                league_conceded = float(value)

    model = model if model is not None else TrailingGoalsAttackDefence()
    model.fit(TrainingWindow(window_frame))

    # Build the prediction frame from the live schedule (one row per team-side). Every column the
    # model's predict() reads is present; realised outcome columns are filled with nulls it ignores.
    rows: list[dict[str, object]] = []
    for r in schedule.iter_rows(named=True):
        team_id = int(r["team_id"])
        opponent_id = int(r["opponent_team_id"])
        team_code = team_map.get(team_id)
        opponent_code = team_map.get(opponent_id)
        if team_code is None or opponent_code is None:
            continue
        rows.append(
            {
                "season": season,
                "gw": int(r["gw"]),
                "fixture": int(r["fixture"]),
                "was_home": bool(r["was_home"]),
                "team_code": team_code,
                "opponent_team_code": opponent_code,
                "goals_for": None,
                "goals_against": None,
                "team_xg": None,
                "team_xgc": None,
                "fdr": None,
            }
        )
    if not rows:
        return {}, league_conceded
    fixtures_frame = pl.DataFrame(rows)
    predictions = model.predict(fixtures_frame)
    by_team: dict[tuple[int, int], Distribution] = {}
    for row_map, distribution in zip(
        fixtures_frame.iter_rows(named=True), predictions, strict=True
    ):
        if distribution is None:
            continue
        by_team[(int(row_map["fixture"]), int(row_map["team_code"]))] = distribution
    return by_team, league_conceded


@dataclass(frozen=True, slots=True)
class ProspectivePointsRecord:
    season: str
    gw: int
    fixture: int
    kickoff_time: datetime
    code: int
    position: str
    team_id: int
    team_code: int | None
    opponent_team_id: int
    was_home: bool
    expected_points: float
    expected_bonus: float
    availability_status: str
    availability_multiplier: float
    availability_adjusted_points: float
    stage_a_league_average_team: bool
    cold_start_player: bool
    transferred_no_rescale: bool
    distribution: Distribution
    goal_involvement: GoalInvolvementFixture | None = None


@dataclass(frozen=True, slots=True)
class ProspectiveTeamFixtureRecord:
    """One club's modelled scoring and conceding for one scheduled fixture.

    Derived entirely from the Stage A team-goal distributions the composer already consumes:
    ``lambda_against`` is the opponent's own scored expectation and the clean sheet is the
    opponent's zero mass. Nothing is re-modelled here.
    """

    season: str
    gw: int
    fixture: int
    kickoff_time: datetime
    team_id: int
    team_code: int | None
    opponent_team_id: int
    was_home: bool
    lambda_for: float
    lambda_against: float
    probability_clean_sheet: float
    goals_for_distribution: Distribution
    stage_a_league_average_team: bool


@dataclass(frozen=True, slots=True)
class ProspectivePlayerTotal:
    code: int
    position: str
    team_id: int
    team_code: int | None
    fixtures: int
    expected_points: float
    availability_adjusted_points: float
    availability_status: str
    cold_start_player: bool
    transferred_no_rescale: bool


@dataclass(frozen=True, slots=True)
class ProspectivePlayerMetadata:
    """Deadline-known metadata and forecast flags for one stable player identity."""

    code: int
    web_name: str | None
    position: str
    team_id: int
    team_code: int | None
    now_cost: int | None
    selected_by_percent: float | None
    availability_status: str
    chance_of_playing: float | None
    availability_multiplier: float
    cold_start_player: bool
    attacking_signal_cold_start: bool
    assist_signal_cold_start: bool
    transferred_no_rescale: bool


@dataclass(frozen=True, slots=True)
class ProspectivePointsResult:
    as_of: datetime
    season: str
    gw_from: int
    gw_to: int
    draws: int
    base_seed: int
    max_points: int
    roster_size: int
    fixture_count: int
    attacking_mode: str
    share_signal_kind: str
    appearance_mode: str
    # Provenance label for the prior-season availability rule the appearance path ran
    # with ("min5_apps_v1" for the rostered_decay opt-in, "none" otherwise). Runs with
    # different prior semantics never share an identical label.
    appearance_prior_rule: str
    assists_mode: str
    freshness_cold_start: bool
    records: tuple[ProspectivePointsRecord, ...]
    team_records: tuple[ProspectiveTeamFixtureRecord, ...]
    players: tuple[ProspectivePlayerMetadata, ...]
    player_totals: tuple[ProspectivePlayerTotal, ...]
    component_names: dict[str, str]
    commit_sha: str | None
    worktree_clean: bool
    config_sha256: str | None
    archive_sha256: str | None
    phase2_contract_version: str
    phase2_config_sha256: str | None
    phase3_contract_version: str
    phase3_config_sha256: str | None
    bootstrap_capture_id: str
    bootstrap_known_at: datetime
    bootstrap_payload_sha256: str
    schedule_capture_ids: tuple[str, ...]
    selectable_player_registry_sha256: str
    football_environment_provenance: dict[str, Any] | None = None
    shadow_incumbent: ProspectivePointsResult | None = None
    player_history_provenance: dict[str, Any] | None = None
    player_components_provenance: dict[str, str] | None = None
    goal_involvement_parameters: str | None = None


def _stage_a_uses_league_average(
    *,
    team_code: int | None,
    opponent_code: int | None,
    known_team_codes: frozenset[int],
    opponent_conceded_unresolved: bool,
) -> bool:
    """Whether a player-fixture used a league-average (1.0x) Stage A rating.

    The fitted Stage A model resolves a club's attack and the opponent's defence multiplicatively
    and falls back to the ``1.0`` league-average multiplier for any ``team_code`` absent from its
    fitted ratings, so a club with no archive history (a promoted side) is treated as
    league-average rather than with the promoted-team prior. A player's own team drives his goals
    via ``lambda_team`` and the opponent drives conceded goals / clean sheets, so either side
    hitting the fallback makes the prediction league-average-informed.

    ``known_team_codes`` is the fitted model's resolved set; a ``None`` code (an unresolvable
    bootstrap team_id) and an out-of-window code both count as league-average.
    ``opponent_conceded_unresolved`` folds in the prior flag condition (no conceded distribution
    was produced at all), now subsumed by the opponent check but kept explicit.
    """
    return (
        opponent_conceded_unresolved
        or team_code not in known_team_codes
        or opponent_code not in known_team_codes
    )


def predict_prospective_points(
    con: duckdb.DuckDBPyConnection,
    *,
    as_of: datetime,
    season: str = DEFAULT_SEASON,
    gw_from: int = DEFAULT_GW_FROM,
    gw_to: int = DEFAULT_GW_TO,
    attacking: str = "v3",
    appearance: str = "rostered_decay",
    share_signal: str = "auto",
    assists: str = "coupled",
    player_components: str = "incumbent",
    suite: PointsComponentSuite | None = None,
    draws: int = DEFAULT_DRAWS,
    base_seed: int = BASE_SEED,
    max_points: int = DEFAULT_MAX_POINTS_FULL,
    db_path: Path | str | None = None,
    repo: Path | None = None,
    football_environment_primary: str | None = None,
    sdp_refresh_failure: str | None = None,
    include_v3_score_evidence: bool = False,
) -> ProspectivePointsResult:
    """Compose prospective full-points xP for ``season`` GW ``gw_from``..``gw_to`` at ``as_of``."""
    if player_components not in {"incumbent", "trained", "v3"}:
        raise ValueError("unknown player component mode")
    if player_components in {"trained", "v3"} and (attacking != "v3" or assists != "coupled"):
        raise ValueError("trained/v3 player components require coupled goals and assists")
    if gw_to < gw_from:
        raise ValueError(f"gw_to ({gw_to}) < gw_from ({gw_from})")
    if attacking not in {"v1", "v3"}:
        raise ValueError(f"attacking must be 'v1' or 'v3', got {attacking!r}")
    if appearance not in {"model", "seasonal", "rostered_decay"}:
        raise ValueError(
            f"appearance must be 'model', 'seasonal', or 'rostered_decay', got {appearance!r}"
        )
    decay_c = ROSTERED_DECAY_C
    if appearance == "rostered_decay" and decay_c is None:
        raise ValueError(
            "rostered_decay appearance mode has no evaluated decay constant "
            "(ROSTERED_DECAY_C); run config/appearance_decay_evaluation.yaml's single "
            "evaluation before using it"
        )
    if share_signal not in {"auto", "xg", "threat"}:
        raise ValueError(f"share_signal must be 'auto', 'xg', or 'threat', got {share_signal!r}")
    if assists not in {"coupled", "v1"}:
        raise ValueError(f"assists must be 'coupled' or 'v1', got {assists!r}")
    resolved_suite = suite or default_component_suite()
    if football_environment_primary not in {None, "sdp_v2", "disabled"}:
        raise ValueError("football_environment_primary must be sdp_v2 or disabled")
    environment_config = (
        load_football_environment() if football_environment_primary != "disabled" else None
    )
    use_sdp = (
        environment_config is not None
        and (football_environment_primary or environment_config.football_environment_primary)
        == "sdp_v2"
    )

    if include_v3_score_evidence and (player_components != "v3" or not use_sdp):
        raise ValueError(
            "V3 score evidence requires primary V3 with sdp_v2 and v3 player components"
        )

    # 0. Freshness gate: refuse to emit if the current season's most-recent-completed gameweek is
    #    not captured. Season start is a legitimate cold start and passes.
    freshness = require_prospective_freshness(con, as_of=as_of)

    rules = load_scoring_rules(TARGET_RULESET)
    if rules.bps is None:
        raise SystemExit("scoring_2026_27.yaml has no bps block; nothing to compose bonus from")
    bps = rules.bps
    bps_config = BpsSimConfig()
    phase2_config = load_phase2_evaluation()
    phase3_config = load_phase3_evaluation()
    bins = MinuteBins.from_config(phase2_config)
    bin_minutes = representative_minutes(bins.ranges)
    lookup = PointsLookup(rules, bin_minutes=bin_minutes)
    bps_lookup = BpsExactLookup(
        bps,
        bin_minutes=bin_minutes,
        clean_sheet_minimum_minutes=rules.clean_sheets.minimum_minutes,
    )
    extra = ExtraScoring(
        saves_unit=rules.saves.unit,
        dc_points=rules.defensive_contribution.points,
        saves_positions=rules.saves.positions,
        dc_positions=frozenset(rules.defensive_contribution.thresholds),
    )

    # 1. Roster + schedule from the versioned live tables (known_at <= as_of).
    view = PointInTimeView(FeatureSource(con), AsOf(as_of))
    registry = view.player_registry()
    reg_codes: list[Any] = registry["code"].to_list()
    reg_positions: list[Any] = registry["position"].to_list()
    reg_teams: list[Any] = registry["team_id"].to_list()

    gws = list(range(gw_from, gw_to + 1))
    schedule = view.schedule(seasons=[season]).filter(
        (pl.col("season") == pl.lit(season)) & (pl.col("gw").is_in(gws))
    )
    fixture_count = int(schedule["fixture"].n_unique()) if schedule.height else 0

    bootstrap = live_bootstrap_snapshot(con, season, as_of)
    team_map = team_code_map_live(bootstrap)
    live_metadata = player_metadata_live(bootstrap)
    # The trailing-eligibility rule's "current club": the deadline-known registry club, not the
    # last club a player appeared for (those differ exactly for the stale movers the rule drops).
    current_club = {
        code: team_map[m.team_id] for code, m in live_metadata.items() if m.team_id in team_map
    }
    selected_schedule_capture_ids = schedule_capture_ids(
        con,
        season=season,
        as_of=as_of,
        gw_from=gw_from,
        gw_to=gw_to,
    )
    player_history = load_player_history(con, as_of)
    if (
        not freshness.cold_start
        and player_history.filter(
            (pl.col("season") == freshness.most_recent_completed_season)
            & (pl.col("gw") == freshness.most_recent_completed_gw)
        ).is_empty()
    ):
        raise ValueError("latest completed GW is captured but absent from consumed player history")
    frontier = _trailing_frontier_season(con, as_of)
    adopted_adapter = None
    adopted_provenance = None
    event_parameters = None
    v3_runtime: V3PreparedRuntime | None = None
    if player_components == "v3":
        v3_cfg, v3_sha = load_v3_engine_config(config_dir())
        event_config, event_sha = load_event_config(config_dir())
        event_parameters = (
            (config_dir() / "goal_involvement_production.json").read_bytes().decode("utf-8")
        )
        if hashlib.sha256(event_parameters.encode()).hexdigest() != event_sha:
            raise ValueError("event configuration changed while loading")
        if not v3_cfg.enabled:
            raise ValueError("v3 engine configuration is disabled")
        v3_runtime = build_v3_runtime(
            con,
            repo=repo or repo_root(),
            config=v3_cfg,
            config_sha256=v3_sha,
            as_of=as_of,
            season=season,
            player_history=player_history,
            bootstrap_data=bootstrap.data,
            team_map=team_map,
        )
        adopted_provenance = {
            "model": v3_cfg.name,
            "config_sha256": v3_sha,
            "gk_bps_residual": v3_cfg.player_hyperparameters.gk_bps_residual,
            "goal_involvement_config_sha256": event_sha,
            "serving": event_config.serving,
            "scientific_status": v3_cfg.scientific_status,
        }
    elif player_components == "trained":
        adopted, adopted_sha = load_component_config(config_dir())
        event_config, event_sha = load_event_config(config_dir())
        event_parameters = (
            (config_dir() / "goal_involvement_production.json").read_bytes().decode("utf-8")
        )
        if hashlib.sha256(event_parameters.encode()).hexdigest() != event_sha:
            raise ValueError("event configuration changed while loading")
        if as_of <= event_config.training_cutoff or not adopted.enabled:
            raise ValueError("trained player configuration is disabled or not cutoff-known")
        observations = [
            Observation(
                season=r["season"],
                gw=r["gw"],
                fixture=r["fixture"],
                code=r["code"],
                team_code=r["team_code"],
                position=Position.from_archive_label(r["position"]),
                kickoff=r["kickoff_time"],
                minutes=r["minutes"],
                goals=r["goals_scored"],
                assists=r["assists"],
                xg=r["expected_goals"],
                xa=r["expected_assists"],
                dc=r["defensive_contribution"],
            )
            for r in player_history.iter_rows(named=True)
        ]
        adopted_adapter = FrozenPlayerAdapter(
            observations,
            cutoff=as_of,
            season=season,
            gw=gw_from,
            frontier_season=frontier or season,
            config=adopted,
        )
        adopted_provenance = {
            "model": adopted.name,
            "config_sha256": adopted_sha,
            "goal_involvement_config_sha256": event_sha,
            "serving": event_config.serving,
            "scientific_status": adopted.scientific_status,
        }
    trailing_history = player_history.filter(
        pl.col("code").is_in(list(current_club))
        & (
            (pl.col("season") >= frontier if frontier is not None else pl.lit(False))
            | (
                pl.col("team_code")
                == pl.col("code").replace_strict(current_club, default=None, return_dtype=pl.Int64)
            )
        )
    )
    player_history_evidence = history_provenance(
        con, player_history, as_of, trailing=trailing_history
    )
    trailing = trailing_ict(con, as_of, current_club=current_club, history=player_history)
    last_team = last_team_code(con, as_of, current_club=current_club, history=player_history)
    # "With history" means with ELIGIBLE history (owner rule 2026-08-17): a player whose every
    # archived row is stale and at a former club is a cold start, not a transfer.
    codes_with_history = set(last_team)
    # The availability rule is scoped to the rostered_decay mode ONLY: `seasonal` consumes
    # the exact pre-branch prior map (inputs included), so it stays truly bit-for-bit.
    prior_rule_bound: int | None = (
        _PRIOR_SEASON_MIN_APPEARANCES if appearance == "rostered_decay" else None
    )
    prior_appearance = (
        prior_season_appearance_rate(
            con,
            as_of,
            current_club=current_club,
            unavailable_prior_min_appearances=prior_rule_bound,
        )
        if appearance in {"seasonal", "rostered_decay"}
        else {}
    )
    trailing5_bins = (
        trailing5_minute_bins(con, as_of, bins, current_club=current_club, history=player_history)
        if appearance in {"seasonal", "rostered_decay"}
        else {}
    )
    # Rostered current-season gameweeks before the cutoff: the rostered-decay weight's n. A
    # rostered gameweek is one the player has a consumed row for (played or DNP -- he was in
    # the squad), from the same cutoff-filtered history everything else reads.
    rostered_gws_by_code: dict[int, int] = (
        {
            int(row["code"]): int(row["n"])
            for row in player_history.filter(pl.col("season") == season)
            .group_by("code")
            .agg(pl.col("gw").n_unique().alias("n"))
            .iter_rows(named=True)
        }
        if appearance == "rostered_decay"
        else {}
    )

    # 2. Point-in-time component histories + fitted models (identical construction to the v3 fold).
    minutes_history = tuple(_history_rows(player_history))
    player_history_frame = player_history.with_columns(
        pl.col("kickoff_time").dt.convert_time_zone("UTC").dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    ).rename({"goals_scored": "goals"})
    goals_history: list[PlayerHistoryRow] = []
    assists_history: list[AssistHistoryRow] = []
    saves_history: list[GkSavesHistoryRow] = []
    dc_history: list[DcHistoryRow] = []
    for r in player_history_frame.iter_rows(named=True):
        position = Position.from_archive_label(r["position"])
        if r["goals"] is not None:
            goals_history.append(
                PlayerHistoryRow(
                    season=r["season"],
                    gw=r["gw"],
                    fixture=r["fixture"],
                    kickoff_time=r["kickoff_time"],
                    code=r["code"],
                    position=position,
                    goals=r["goals"],
                    expected_goals=r["expected_goals"],
                )
            )
        if r["assists"] is not None:
            assists_history.append(
                AssistHistoryRow(
                    season=r["season"],
                    gw=r["gw"],
                    fixture=r["fixture"],
                    kickoff_time=r["kickoff_time"],
                    code=r["code"],
                    position=position,
                    assists=r["assists"],
                    minutes=r["minutes"],
                    expected_assists=r["expected_assists"],
                    creativity=r["creativity"],
                )
            )
        saves_history.append(
            GkSavesHistoryRow(
                position=position,
                minutes=r["minutes"],
                saves=r["saves"],
                goals_conceded=r["goals_conceded"],
            )
        )
        if r["defensive_contribution"] is not None:
            dc_history.append(
                DcHistoryRow(
                    code=r["code"],
                    position=position,
                    minutes=r["minutes"],
                    defensive_contribution=r["defensive_contribution"],
                )
            )

    minutes_model = resolved_suite.fit_minutes(minutes_history, as_of)
    goals_model = resolved_suite.fit_goals(goals_history)
    assists_model = resolved_suite.fit_assists(assists_history)
    saves_model = resolved_suite.fit_saves(saves_history)
    dc_model = resolved_suite.fit_dc(dc_history, rules.defensive_contribution.thresholds)
    residual_rows = residual_training_rows(player_history)
    residual_model = fit_residual_model(
        residual_rows,
        bps,
        prior_strength=bps_config.prior_strength,
        trailing_window=bps_config.trailing_window,
        ridge_lambda=bps_config.ridge_lambda,
        sigma_floor=bps_config.sigma_floor,
        sd_floor=bps_config.sd_floor,
        minimum_position_rows=bps_config.minimum_position_rows,
    )

    # 3. Stage A conceded distributions predicted over the scheduled fixtures.
    from fpl.validate.baselines import TrailingGoalsAttackDefence

    stage_a_model = TrailingGoalsAttackDefence()
    team_scored, league_conceded = prospective_team_scored(
        con,
        season=season,
        as_of=as_of,
        team_map=team_map,
        schedule=schedule,
        model=stage_a_model,
    )
    # team_codes the fitted Stage A ratings resolve; everyone else (a promoted side with no archive
    # history) ran on the 1.0x league-average fallback and is flagged below.
    known_team_codes = stage_a_model.known_team_codes()
    league_conceded_dist = poisson_pmf(max(league_conceded, 1e-6))

    environment_provenance = None
    incumbent_scored = team_scored
    incumbent_codes = known_team_codes
    data_health: dict[int, str | None] = {}
    if use_sdp:
        from fpl.models.sdp_environment import FrozenSdpModel, select_environments
        from fpl.storage.sdp_diagnostics import fixture_data_health
        from fpl.storage.sdp_runtime import SdpHealthError, SdpState, load_sdp_state

        assert environment_config is not None
        model = None
        model_failure = None
        try:
            state = load_sdp_state(con, cutoff=as_of, season=season)
        except Exception as error:
            # SDP is optional operational infrastructure. Incumbent/FPL exceptions outside
            # this boundary still propagate and must never be hidden by a provider fallback.
            state = SdpState(global_failure="SDP_SCHEMA_FALLBACK", diagnostics=[str(error)])
        if sdp_refresh_failure is not None:
            state.global_failure = "SDP_SOURCE_FALLBACK"
            state.diagnostics.append(sdp_refresh_failure)
        try:
            model = FrozenSdpModel.load(repo or repo_root(), environment_config, as_of)
        except (OSError, ValueError, KeyError, TypeError) as error:
            model_failure = (
                error.reason if isinstance(error, SdpHealthError) else "SDP_SCHEMA_FALLBACK"
            )
            state.diagnostics.append(str(error))
        if v3_runtime is not None:
            data_health = fixture_data_health(
                state=state, cutoff=as_of, season=season, schedule=schedule, team_map=team_map
            )
        team_scored, environment_provenance = select_environments(
            state=state,
            model=model,
            model_failure=model_failure,
            cutoff=as_of,
            season=season,
            schedule=schedule,
            team_map=team_map,
            incumbent=team_scored,
        )
        environment_provenance["configuration"] = environment_config.model_dump(mode="json")
        environment_provenance["fpl_snapshot_known_at"] = bootstrap.known_at.isoformat()
        environment_provenance["fpl_snapshot_payload_sha256"] = bootstrap.payload_sha256
        environment_provenance["fpl_snapshot_capture_id"] = bootstrap.capture_id
        from fpl.features.sdp_workload import workload_features
        from fpl.storage.sdp_runtime import workload_at

        try:
            workload_versions = workload_at(con, as_of)
            environment_provenance["workload"] = [
                workload_features(workload_versions, code=code, team_code=club, cutoff=as_of)
                for code, club in sorted(current_club.items())
            ]
            environment_provenance["workload_sources"] = [
                {
                    k: v[k]
                    for k in ("version_id", "known_at", "normalization_version", "source_versions")
                }
                for v in workload_versions
            ]
        except (DuckDBError, ValueError, KeyError, TypeError) as error:
            environment_provenance["workload_unavailable"] = str(error)

    gk_shadow_parameters = None
    gk_shadow_rows: list[dict[str, Any]] = []
    if (
        environment_config is not None
        and environment_provenance is not None
        and environment_config.gk_saves_candidate_mode == "shadow"
    ):
        try:
            shadow_body = (
                (repo or repo_root()) / environment_config.gk_shadow_parameters
            ).read_bytes()
            if (
                hashlib.sha256(shadow_body).hexdigest()
                != environment_config.gk_shadow_parameters_sha256
            ):
                raise ValueError("GK shadow parameter hash mismatch")
            candidate_parameters = json.loads(shadow_body)
            if datetime.fromisoformat(candidate_parameters["known_at"]) <= as_of:
                gk_shadow_parameters = candidate_parameters
                environment_provenance["gk_saves_shadow_parameters"] = candidate_parameters
                environment_provenance["gk_saves_shadow_parameter_sha256"] = (
                    environment_config.gk_shadow_parameters_sha256
                )
        except (OSError, ValueError, TypeError, KeyError) as error:
            environment_provenance["gk_saves_shadow_unavailable"] = str(error)

    # 3b. Team-coupled (V3) goals allocation inputs. The share signal (xG vs threat) is resolved per
    #     season on one scale: `--share-signal auto` uses xG for an xG-era target (default), so a
    #     clinical finisher / penalty taker takes a larger, grounded share (xG embeds penalty xG).
    #     Only built for the coupled path.
    share_window = 5
    signal_kind = resolve_share_signal_kind(
        season,
        frozenset(phase3_config.xg_signal_policy.xg_covered_seasons),
        share_signal,
    )
    signal_by_code: dict[int, float | None] = {}
    pos_signal_mean = 0.0
    if attacking == "v3":
        appeared, pos_signal_mean = appeared_attack_signals(
            con, as_of, kind=signal_kind, current_club=current_club, history=player_history
        )
        signal_by_code = {
            code: mean_trailing_signal(rows, kind=signal_kind, window=share_window)
            for code, rows in appeared.items()
        }

    # 3c. Team-coupled ASSISTS allocation inputs (mirror of 3b). Team assists scale with team goals
    #     by the measured league assist rate (~0.90); the assisted-goal total is allocated by an
    #     xA-share (creativity pre-xG), so a genuine creator takes a large, grounded assist share.
    #     The signal packs (xA, creativity) in the (measured, fallback) slots, so the committed
    #     `mean_trailing_signal` window is reused via the slot-mapped kind below.
    assist_kind = resolve_assist_signal_kind(
        season,
        frozenset(phase3_config.xg_signal_policy.xg_covered_seasons),
        share_signal,
    )
    assist_slot_kind = "expected_goals" if assist_kind == "expected_assists" else "threat"
    assist_signal_by_code: dict[int, float | None] = {}
    pos_assist_signal_mean = 0.0
    assist_rate = 0.90
    if assists == "coupled":
        assist_appeared, pos_assist_signal_mean = appeared_assist_signals(
            con, as_of, kind=assist_kind, current_club=current_club, history=player_history
        )
        assist_signal_by_code = {
            code: mean_trailing_signal(rows, kind=assist_slot_kind, window=share_window)
            for code, rows in assist_appeared.items()
        }
        assist_rate = league_assist_rate(con, as_of, history=player_history)

    # 4. Assemble targets: registry players x their scheduled fixtures, grouped by fixture (the
    #    whole-fixture population is both teams -- exactly the bonus-ranking population).
    fixtures_by_team: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for r in schedule.iter_rows(named=True):
        fixtures_by_team[int(r["team_id"])].append(
            {
                "gw": int(r["gw"]),
                "fixture": int(r["fixture"]),
                "kickoff_time": r["kickoff_time"],
                "opponent_team_id": int(r["opponent_team_id"]),
                "was_home": bool(r["was_home"]),
            }
        )

    # A pending target carries every component EXCEPT goals, plus the V1 goals fallback and the
    # coupling inputs (team_code, trailing share signal, appearance probability). The goals
    # component is finalised per fixture in phase 5, because the team-coupled (V3) path allocates a
    # whole club's Stage A team-goal total among its players and so cannot be decided one row at a
    # time.
    @dataclass(frozen=True, slots=True)
    class _Pending:
        code: int
        position: Position
        team_id: int
        team_code: int | None
        opponent_team_id: int
        was_home: bool
        gw: int
        kickoff_time: datetime
        minutes: tuple[float, float, float, float]
        v1_assists: Distribution
        team_goals_conceded: Distribution
        saves: Distribution
        dc_hit_probability: float
        residual_mean: float
        residual_sigma: float
        v1_goals: Distribution
        signal: float
        signal_cold_start: bool
        assist_signal: float
        assist_signal_cold_start: bool
        p_play: float
        stage_a_league_average: bool
        cold_start: bool
        transferred: bool

    # Dearest ESTABLISHED same-position team-mate per (team, position). A cold start priced
    # below one of these is capped by the price prior: measured, such a newcomer appears 0.284
    # of the time while the price curve alone would hand him up to 0.85.
    established_price: dict[tuple[int, str], int] = {}
    for entry_index in range(len(reg_codes)):
        mate_code = int(reg_codes[entry_index])
        if mate_code not in codes_with_history:
            continue
        mate_rate, mate_rows = prior_appearance.get(mate_code, (None, 0))
        if mate_rate is None or mate_rate < INCUMBENT_APPEARANCE_THRESHOLD:
            continue
        if mate_rows < _MIN_PRIOR_SEASON_ROWS:
            continue
        mate_meta = live_metadata.get(mate_code)
        if mate_meta is None or mate_meta.now_cost is None:
            continue
        mate_key = (int(reg_teams[entry_index]), str(reg_positions[entry_index]))
        if mate_meta.now_cost > established_price.get(mate_key, 0):
            established_price[mate_key] = mate_meta.now_cost

    by_fixture: dict[int, list[_Pending]] = defaultdict(list)
    player_metadata: list[ProspectivePlayerMetadata] = []
    for index in range(len(reg_codes)):
        code = int(reg_codes[index])
        position = Position(str(reg_positions[index]))
        team_id = int(reg_teams[index])
        metadata = live_metadata.get(code)
        if metadata is None:
            raise ValueError(f"registry code {code} is absent from deadline-known bootstrap")
        if metadata.team_id != team_id:
            raise ValueError(
                f"registry/bootstrap team mismatch for code {code}: {team_id} != {metadata.team_id}"
            )
        team_code = team_map.get(team_id)
        cold_start = code not in codes_with_history
        transferred = (
            (not cold_start) and team_code is not None and last_team.get(code) != team_code
        )
        influence, creativity = trailing.get(code, (0.0, 0.0))
        raw_signal = signal_by_code.get(code)
        signal_cold_start = raw_signal is None
        signal_value = pos_signal_mean if raw_signal is None else raw_signal
        raw_assist_signal = assist_signal_by_code.get(code)
        assist_signal_cold_start = raw_assist_signal is None
        assist_signal_value = (
            pos_assist_signal_mean if raw_assist_signal is None else raw_assist_signal
        )
        status = metadata.status
        chance = metadata.chance_of_playing
        mult = availability_multiplier(status, chance)
        player_metadata.append(
            ProspectivePlayerMetadata(
                code=code,
                web_name=metadata.web_name,
                position=position.value,
                team_id=team_id,
                team_code=team_code,
                now_cost=metadata.now_cost,
                selected_by_percent=metadata.selected_by_percent,
                availability_status=status,
                chance_of_playing=chance,
                availability_multiplier=mult,
                cold_start_player=cold_start,
                attacking_signal_cold_start=attacking == "v3" and signal_cold_start,
                assist_signal_cold_start=assists == "coupled" and assist_signal_cold_start,
                transferred_no_rescale=transferred,
            )
        )
        for fx in fixtures_by_team.get(team_id, ()):
            fixture = fx["fixture"]
            opponent_team_id = fx["opponent_team_id"]
            was_home = fx["was_home"]
            gw = fx["gw"]
            kickoff_ts: datetime = fx["kickoff_time"]
            minutes_target = TargetRow(
                season=season,
                gw=gw,
                fixture=fixture,
                kickoff_time=kickoff_ts,
                code=code,
                position=position,
                team_id=team_id,
                opponent_team_id=opponent_team_id,
                was_home=was_home,
            )
            stage_c_target = TargetRowProjection(
                season=season,
                gw=gw,
                fixture=fixture,
                kickoff_time=kickoff_ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
                code=code,
                position=position,
                team_id=team_id,
                opponent_team_id=opponent_team_id,
                was_home=was_home,
            )
            minutes_dist = minutes_model.predict(minutes_target)
            if cold_start:
                # No eligible history at all: the minutes model can only return its constant
                # position prior, so every newcomer at a club reads the same. Launch price is
                # the one deadline-known field that separates them (see
                # `fpl.models.price_starter_prior`). Players WITH history are untouched.
                dearest_established = established_price.get((team_id, position.value))
                minutes_dist = apply_price_starter_prior(
                    minutes_dist,
                    price=metadata.now_cost,
                    position=position,
                    behind_established_incumbent=(
                        dearest_established is not None
                        and metadata.now_cost is not None
                        and dearest_established > metadata.now_cost
                    ),
                )
            if appearance == "seasonal":
                # Recent appearance is the equal-weighted trailing-5 (no recency weight); the fitted
                # model is the fallback only when there are too few trailing rows to average.
                recent = trailing5_bins.get(code)
                base_dist = (
                    recent[0]
                    if recent is not None and recent[1] >= _MIN_TRAILING5_ROWS
                    else minutes_dist
                )
                prior_rate, prior_n = prior_appearance.get(code, (None, 0))
                minutes_dist = season_boundary_minutes(
                    base_dist,
                    prior_rate=prior_rate,
                    prior_n=prior_n,
                    target_month=kickoff_ts.month,
                )
            elif appearance == "rostered_decay":
                # Same real minutes path (equal-weighted shrunk trailing-5, prior-season rate
                # under the not-available rule); only the blend weight differs: w(n) decays in
                # the player's rostered current-season gameweeks instead of the target month.
                recent = trailing5_bins.get(code)
                base_dist = (
                    recent[0]
                    if recent is not None and recent[1] >= _MIN_TRAILING5_ROWS
                    else minutes_dist
                )
                prior_rate, prior_n = prior_appearance.get(code, (None, 0))
                minutes_dist = rostered_decay_minutes(
                    base_dist,
                    prior_rate=prior_rate,
                    prior_n=prior_n,
                    rostered_gws=rostered_gws_by_code.get(code, 0),
                    decay_c=cast(float, decay_c),
                )
            v1_goals = goals_model.predict(stage_c_target)
            v1_assists = assists_model.predict(stage_c_target)

            opponent_code = team_map.get(opponent_team_id)
            conceded_dist = (
                team_scored.get((fixture, opponent_code)) if opponent_code is not None else None
            )
            stage_a_league_average = _stage_a_uses_league_average(
                team_code=team_code,
                opponent_code=opponent_code,
                known_team_codes=known_team_codes,
                opponent_conceded_unresolved=conceded_dist is None,
            )
            if conceded_dist is None:
                conceded_dist = league_conceded_dist
            lambda_conceded = sum(i * mass for i, mass in enumerate(conceded_dist))
            saves_dist = saves_model.predict(position, lambda_conceded)
            if (
                gk_shadow_parameters is not None
                and position == Position.GK
                and environment_provenance is not None
                and isinstance(saves_model, GkSavesV1)
            ):
                decision = next(
                    d for d in environment_provenance["decisions"] if d["fixture"] == fixture
                )
                predicted_shots = None
                if decision["selector"] == "SDP_PRIMARY":
                    opposite = "away" if was_home else "home"
                    predicted_shots = decision["environment"][opposite]["expected_shots"]
                shadow_distribution = None
                if predicted_shots is not None:
                    # H's unchanged saved pooled-precision chain; it never enters _Pending.
                    rate = (
                        predicted_shots
                        * gk_shadow_parameters["precision"]["fraction"]
                        * saves_model.save_rate
                    )
                    shadow_distribution = goal_poisson_pmf(rate)
                gk_shadow_rows.append(
                    {
                        "code": code,
                        "fixture": fixture,
                        "gw": gw,
                        "team_code": team_code,
                        "conditional_saves_pmf": shadow_distribution,
                        "minutes_pmf": minutes_dist,
                        "incumbent_conditional_saves_pmf": saves_dist,
                        "save_fraction": saves_model.save_rate,
                        "predicted_opponent_shots": predicted_shots,
                        "selector": decision["selector"],
                        "mode": "shadow_only",
                    }
                )
            dc_probability = dc_model.predict(code, position)
            residual_mean = _residual_prediction(
                residual_model,
                code=code,
                position=position.value,
                influence=influence,
                creativity=creativity,
            )
            # Appearance probability from the composer's own minutes component (P(minutes >= 1)).
            p_play = max(0.0, min(1.0, 1.0 - minutes_dist[0]))
            by_fixture[fixture].append(
                _Pending(
                    code=code,
                    position=position,
                    team_id=team_id,
                    team_code=team_code,
                    opponent_team_id=opponent_team_id,
                    was_home=was_home,
                    gw=gw,
                    kickoff_time=kickoff_ts,
                    minutes=minutes_dist,
                    v1_assists=v1_assists,
                    team_goals_conceded=conceded_dist,
                    saves=saves_dist,
                    dc_hit_probability=dc_probability,
                    residual_mean=residual_mean,
                    residual_sigma=residual_model.sigma(position.value),
                    v1_goals=v1_goals,
                    signal=signal_value,
                    signal_cold_start=signal_cold_start,
                    assist_signal=assist_signal_value,
                    assist_signal_cold_start=assist_signal_cold_start,
                    p_play=p_play,
                    stage_a_league_average=stage_a_league_average,
                    cold_start=cold_start,
                    transferred=transferred,
                )
            )

    def _fixture_goals(pending: list[_Pending], fixture: int) -> dict[int, Distribution]:
        """Goals distribution per code for one fixture: team-coupled (V3) or independent (V1)."""
        if attacking != "v3":
            return {p.code: p.v1_goals for p in pending}
        goals: dict[int, Distribution] = {}
        by_team: dict[int, list[_Pending]] = defaultdict(list)
        for p in pending:
            if p.team_code is None:
                goals[p.code] = p.v1_goals  # unresolved club -> fall back to the independent rate
            else:
                by_team[p.team_code].append(p)
        for team_code, roster_pending in by_team.items():
            own_scored = team_scored.get((fixture, team_code))
            if own_scored is None:  # Stage A uninformative for this club -> independent fallback
                for p in roster_pending:
                    goals[p.code] = p.v1_goals
                continue
            lambda_team = sum(i * mass for i, mass in enumerate(own_scored))
            roster = [_RosterEntry(p.code, p.signal, p.signal_cold_start) for p in roster_pending]
            p_play_map = {p.code: p.p_play for p in roster_pending}
            allocated = allocate_minutes_gated_rates(
                roster, p_play_map, lambda_team, minutes_gating=True
            )
            for p in roster_pending:
                rate, _path = allocated[p.code]
                # The allocated rate is unconditional (it already carries p_play); the composer
                # gates on the minutes draw, so hand it the conditional-on-appearance rate.
                goals[p.code] = goal_poisson_pmf(conditional_rate(rate, p.p_play, cap=lambda_team))
        return goals

    def _fixture_assists(pending: list[_Pending], fixture: int) -> dict[int, Distribution]:
        """Assists distribution per code: team-coupled (assisted-goal total by xA-share) or V1."""
        if assists != "coupled":
            return {p.code: p.v1_assists for p in pending}
        out: dict[int, Distribution] = {}
        by_team: dict[int, list[_Pending]] = defaultdict(list)
        for p in pending:
            if p.team_code is None:
                out[p.code] = p.v1_assists
            else:
                by_team[p.team_code].append(p)
        for team_code, roster_pending in by_team.items():
            own_scored = team_scored.get((fixture, team_code))
            if own_scored is None:
                for p in roster_pending:
                    out[p.code] = p.v1_assists
                continue
            lambda_team = sum(i * mass for i, mass in enumerate(own_scored))
            lambda_assist = lambda_team * assist_rate  # assisted-goal expectation for the club
            roster = [
                _RosterEntry(p.code, p.assist_signal, p.assist_signal_cold_start)
                for p in roster_pending
            ]
            p_play_map = {p.code: p.p_play for p in roster_pending}
            allocated = allocate_minutes_gated_rates(
                roster, p_play_map, lambda_assist, minutes_gating=True
            )
            for p in roster_pending:
                rate, _path = allocated[p.code]
                # Conditional on appearance, exactly as in the goals path above.
                out[p.code] = goal_poisson_pmf(conditional_rate(rate, p.p_play, cap=lambda_assist))
        return out

    # 5. Joint per-fixture composition -> full-points distribution per player.
    v3_player_preds: dict[tuple[int, int], PlayerPredictionV3] = {}
    if v3_runtime is not None:
        overrides: dict[tuple[int, int], float] = {}
        for player in player_metadata:
            meta = live_metadata[player.code]
            end = ban_end(meta.status, meta.chance_of_playing, meta.news, int(season[:4]))
            if end is not None:
                for leg in fixtures_by_team.get(player.team_id, ()):
                    if cleared(leg["kickoff_time"], end):
                        overrides[leg["fixture"], player.code] = 1.0
        v3_roster_dicts = [
            {
                "code": m.code,
                "web_name": m.web_name,
                "position": m.position,
                "team_id": m.team_id,
                "team_code": m.team_code,
                "now_cost": m.now_cost,
                "avail_mult": m.availability_multiplier,
            }
            for m in player_metadata
        ]
        v3_team_scored, v3_player_preds, v3_fix_diag = predict_horizon_v3(
            v3_runtime,
            season=season,
            gw_from=gw_from,
            schedule=schedule,
            team_map=team_map,
            roster_players=v3_roster_dicts,
            fixture_availability=overrides or None,
            use_sdp_football_v3=use_sdp,
            include_v3_score_evidence=include_v3_score_evidence,
            incumbent_team_scored=incumbent_scored,
            sdp_data_health=data_health if use_sdp else None,
            base_seed=base_seed,
            draws=max(draws, 1400),
            max_points=max_points,
        )
        if use_sdp:
            team_scored = v3_team_scored
            known_team_codes = v3_runtime.football_engine.known_team_codes
            if environment_provenance is not None:
                environment_provenance["football_engine_v3"] = {
                    "config_sha256": v3_runtime.config_sha256,
                    "fixtures": {str(k): v for k, v in sorted(v3_fix_diag.items())},
                }

    records: list[ProspectivePointsRecord] = []
    for fixture in sorted(by_fixture):
        targets = by_fixture[fixture]
        if v3_runtime is not None:
            for t in targets:
                v3_pred = v3_player_preds[(fixture, t.code)]
                expected = _expected_points(v3_pred.distribution)
                metadata = live_metadata[t.code]
                status = metadata.status
                chance = metadata.chance_of_playing
                mult = overrides.get((fixture, t.code), availability_multiplier(status, chance))
                opp_code_v3 = team_map.get(t.opponent_team_id)
                v3_league_avg = _stage_a_uses_league_average(
                    team_code=t.team_code,
                    opponent_code=opp_code_v3,
                    known_team_codes=incumbent_codes
                    if data_health.get(fixture)
                    else known_team_codes,
                    opponent_conceded_unresolved=team_scored.get((fixture, opp_code_v3)) is None
                    if opp_code_v3 is not None
                    else True,
                )
                records.append(
                    ProspectivePointsRecord(
                        season=season,
                        gw=t.gw,
                        fixture=fixture,
                        kickoff_time=t.kickoff_time,
                        code=t.code,
                        position=t.position.value,
                        team_id=t.team_id,
                        team_code=t.team_code,
                        opponent_team_id=t.opponent_team_id,
                        was_home=t.was_home,
                        expected_points=expected,
                        expected_bonus=v3_pred.expected_bonus,
                        availability_status=status,
                        availability_multiplier=mult,
                        availability_adjusted_points=mult * expected,
                        stage_a_league_average_team=v3_league_avg,
                        cold_start_player=t.cold_start,
                        transferred_no_rescale=False,
                        distribution=v3_pred.distribution,
                        goal_involvement=GoalInvolvementFixture(
                            probability_zero=v3_pred.ga_prob_zero,
                            probability_one=v3_pred.ga_prob_one,
                            probability_appears=v3_pred.prob_appears_if_fit,
                        ),
                    )
                )
            continue
        goals_by_code = _fixture_goals(targets, fixture)
        assists_by_code = _fixture_assists(targets, fixture)
        dc_by_code: dict[int, tuple[float, ...] | None] = {}
        if adopted_adapter is not None:
            roster_groups: dict[int, list[Target]] = defaultdict(list)
            for t in targets:
                if t.team_code is None:
                    raise ValueError(
                        "trained player components require exact permanent club identity"
                    )
                roster_groups[t.team_code].append(
                    Target(
                        t.code,
                        t.team_code,
                        t.position,
                        t.minutes,
                        goals_by_code[t.code],
                        assists_by_code[t.code],
                        t.dc_hit_probability,
                    )
                )
            for club_code, club_roster in roster_groups.items():
                own_scored = team_scored.get((fixture, club_code))
                if own_scored is None:
                    raise ValueError(
                        "trained player allocation is missing its exact team goal budget"
                    )
                budget = sum(i * p for i, p in enumerate(own_scored))
                predicted = adopted_adapter.predict_roster(
                    club_roster,
                    goal_budget=budget,
                    assist_budget=budget * assist_rate,
                    thresholds=rules.defensive_contribution.thresholds,
                )
                for code, prediction in predicted.items():
                    goals_by_code[code] = prediction.goals
                    assists_by_code[code] = prediction.assists
                    dc_by_code[code] = prediction.dc_by_minutes
        players = [
            FixturePlayer(
                code=t.code,
                components=ComponentDistributions(
                    position=t.position,
                    minutes=t.minutes,
                    goals=goals_by_code[t.code],
                    assists=assists_by_code[t.code],
                    team_goals_conceded=t.team_goals_conceded,
                    saves=t.saves,
                    dc_hit_probability=t.dc_hit_probability,
                    dc_by_minutes=dc_by_code.get(t.code),
                ),
                residual_mean=t.residual_mean,
                residual_sigma=t.residual_sigma,
            )
            for t in targets
        ]
        composed = compose_fixture_full_points(
            players,
            lookup,
            bps_lookup,
            extra,
            fixture_seed=_fixture_seed(base_seed, season, fixture),
            draws=draws,
            max_points=max_points,
            conceded_exposure=MEASURED_CONCEDED_EXPOSURE,
        )
        by_code: dict[int, ComposedPlayer] = {c.code: c for c in composed}
        for t in targets:
            result = by_code[t.code]
            expected = _expected_points(result.distribution)
            metadata = live_metadata[t.code]
            status = metadata.status
            chance = metadata.chance_of_playing
            mult = availability_multiplier(status, chance)
            records.append(
                ProspectivePointsRecord(
                    season=season,
                    gw=t.gw,
                    fixture=fixture,
                    kickoff_time=t.kickoff_time,
                    code=t.code,
                    position=t.position.value,
                    team_id=t.team_id,
                    team_code=t.team_code,
                    opponent_team_id=t.opponent_team_id,
                    was_home=t.was_home,
                    expected_points=expected,
                    expected_bonus=result.expected_bonus,
                    availability_status=status,
                    availability_multiplier=mult,
                    availability_adjusted_points=mult * expected,
                    stage_a_league_average_team=t.stage_a_league_average,
                    cold_start_player=t.cold_start,
                    transferred_no_rescale=t.transferred,
                    distribution=result.distribution,
                    goal_involvement=(
                        GoalInvolvementFixture(
                            probability_zero=fixture_low_counts(
                                t.minutes, goals_by_code[t.code], assists_by_code[t.code]
                            )[0],
                            probability_one=fixture_low_counts(
                                t.minutes, goals_by_code[t.code], assists_by_code[t.code]
                            )[1],
                            probability_appears=t.p_play,
                        )
                        if adopted_adapter is not None
                        else None
                    ),
                )
            )

    # 5b. Team-fixture primitives, read off the SAME Stage A distributions the composer consumed.
    #     Nothing is re-modelled: lambda_against is the opponent's own scored expectation and the
    #     clean sheet is the opponent's zero mass, so these rows cannot disagree with the player
    #     rows they sit beside.
    team_records: list[ProspectiveTeamFixtureRecord] = []
    for r in schedule.iter_rows(named=True):
        team_id = int(r["team_id"])
        opponent_team_id = int(r["opponent_team_id"])
        fixture = int(r["fixture"])
        team_code = team_map.get(team_id)
        opponent_code = team_map.get(opponent_team_id)
        own_scored = team_scored.get((fixture, team_code)) if team_code is not None else None
        opponent_scored = (
            team_scored.get((fixture, opponent_code)) if opponent_code is not None else None
        )
        stage_a_league_average = _stage_a_uses_league_average(
            team_code=team_code,
            opponent_code=opponent_code,
            known_team_codes=incumbent_codes if data_health.get(fixture) else known_team_codes,
            opponent_conceded_unresolved=opponent_scored is None,
        )
        scored = own_scored if own_scored is not None else league_conceded_dist
        conceded = opponent_scored if opponent_scored is not None else league_conceded_dist
        team_records.append(
            ProspectiveTeamFixtureRecord(
                season=season,
                gw=int(r["gw"]),
                fixture=fixture,
                kickoff_time=r["kickoff_time"],
                team_id=team_id,
                team_code=team_code,
                opponent_team_id=opponent_team_id,
                was_home=bool(r["was_home"]),
                lambda_for=sum(i * mass for i, mass in enumerate(scored)),
                lambda_against=sum(i * mass for i, mass in enumerate(conceded)),
                probability_clean_sheet=conceded[0],
                goals_for_distribution=scored,
                stage_a_league_average_team=stage_a_league_average,
            )
        )

    # 6. Per-player horizon totals (sum over the player's fixtures; double gameweeks add).
    totals_acc: dict[int, dict[str, Any]] = {}
    for rec in records:
        acc = totals_acc.setdefault(
            rec.code,
            {
                "position": rec.position,
                "team_id": rec.team_id,
                "team_code": rec.team_code,
                "fixtures": 0,
                "expected_points": 0.0,
                "availability_adjusted_points": 0.0,
                "availability_status": rec.availability_status,
                "cold_start_player": rec.cold_start_player,
                "transferred_no_rescale": rec.transferred_no_rescale,
            },
        )
        acc["fixtures"] += 1
        acc["expected_points"] += rec.expected_points
        acc["availability_adjusted_points"] += rec.availability_adjusted_points
    player_totals = tuple(
        ProspectivePlayerTotal(
            code=code,
            position=acc["position"],
            team_id=acc["team_id"],
            team_code=acc["team_code"],
            fixtures=acc["fixtures"],
            expected_points=acc["expected_points"],
            availability_adjusted_points=acc["availability_adjusted_points"],
            availability_status=acc["availability_status"],
            cold_start_player=acc["cold_start_player"],
            transferred_no_rescale=acc["transferred_no_rescale"],
        )
        for code, acc in sorted(
            totals_acc.items(), key=lambda kv: (-kv[1]["expected_points"], kv[0])
        )
    )

    repo_path = repo or repo_root()
    if environment_provenance is not None:
        environment_provenance["gk_saves_shadow"] = sorted(
            gk_shadow_rows, key=lambda row: (row["fixture"], row["code"])
        )
        selectors = {d["fixture"]: d["selector"] for d in environment_provenance["decisions"]}
        environment_provenance["selector_counts_player_fixture_predictions"] = dict(
            sorted(Counter(selectors[row.fixture] for row in records).items())
        )
        prior_season = f"{int(season[:4]) - 1}-{int(season[:4]) % 100:02d}"
        prior_clubs = {
            row[0]
            for row in con.execute(
                "SELECT DISTINCT team_code FROM mart_dim_team "
                "WHERE season=? AND team_code IS NOT NULL",
                [prior_season],
            ).fetchall()
        }
        environment_provenance["promoted_team_codes"] = (
            sorted(set(team_map.values()) - prior_clubs) if len(prior_clubs) == 20 else None
        )
        environment_provenance["promoted_slice_definition"] = (
            "current PL registry absent from complete immediately preceding PL season dimension"
        )
    prospective_result = ProspectivePointsResult(
        as_of=as_of,
        season=season,
        gw_from=gw_from,
        gw_to=gw_to,
        draws=draws,
        base_seed=base_seed,
        max_points=max_points,
        roster_size=registry.height,
        fixture_count=fixture_count,
        attacking_mode=attacking,
        share_signal_kind=signal_kind if attacking == "v3" else "not_applicable",
        appearance_mode=appearance,
        appearance_prior_rule=(
            "min5_apps_v1"
            if appearance == "rostered_decay" and prior_rule_bound is not None
            else "none"
        ),
        assists_mode=assists,
        freshness_cold_start=freshness.cold_start,
        records=tuple(sorted(records, key=lambda row: (row.fixture, row.code))),
        team_records=tuple(sorted(team_records, key=lambda row: (row.fixture, row.team_id))),
        players=tuple(sorted(player_metadata, key=lambda player: player.code)),
        player_totals=player_totals,
        component_names={
            "minutes": resolved_suite.minutes_name,
            "goals": (
                "minutes_gated_coupled_team_share_attacking_goals_v3 (team-coupled)"
                if attacking == "v3"
                else resolved_suite.goals_name
            ),
            "assists": (
                "team_coupled_xa_share_assists (assist_rate * lambda_team)"
                if assists == "coupled"
                else resolved_suite.assists_name
            ),
            "team_clean_sheet": "sdp_v2_with_incumbent_fallback"
            if use_sdp
            else "trailing_goals_attack_defence",
            "saves": resolved_suite.saves_name,
            "defensive_contribution": resolved_suite.dc_name,
            "bonus": "hybrid_bps_bonus_match_simulator (exact_bps + fold-local residual)",
        },
        commit_sha=_git_head(repo_path),
        worktree_clean=_git_worktree_clean(repo_path),
        config_sha256=_file_sha256(config_dir() / "scoring_2026_27.yaml"),
        archive_sha256=_file_sha256(Path(db_path)) if db_path is not None else None,
        phase2_contract_version=phase2_config.contract_version,
        phase2_config_sha256=_file_sha256(config_dir() / "phase2_evaluation.yaml"),
        phase3_contract_version=phase3_config.contract_version,
        phase3_config_sha256=_file_sha256(config_dir() / "phase3_evaluation.yaml"),
        bootstrap_capture_id=bootstrap.capture_id,
        bootstrap_known_at=bootstrap.known_at,
        bootstrap_payload_sha256=bootstrap.payload_sha256,
        schedule_capture_ids=selected_schedule_capture_ids,
        selectable_player_registry_sha256=selectable_player_registry_sha256(
            bootstrap.data,
            season=season,
        ),
        football_environment_provenance=environment_provenance,
        player_history_provenance=player_history_evidence,
        player_components_provenance=adopted_provenance,
        goal_involvement_parameters=event_parameters,
    )
    if adopted_provenance is not None:
        if v3_runtime is not None:
            prospective_result = replace(
                prospective_result,
                component_names={
                    **prospective_result.component_names,
                    "team_clean_sheet": V3_TEAM_ENGINE if use_sdp else INCUMBENT_TEAM_ENGINE,
                    "minutes": "context_aware_two_stage_minutes_v3",
                    "goals": "hierarchical_per90_npxg_explicit_penalty_v3",
                    "assists": "hierarchical_per90_xa_setpiece_v3",
                    "saves": "opponent_pressure_gk_saves_v3",
                    "defensive_contribution": "opponent_pressure_nb_subcomponents_dc_v3",
                    "bonus": "joint_22_player_2026_27_bps_simulator_v3",
                },
            )
        else:
            prospective_result = replace(
                prospective_result,
                component_names={
                    **prospective_result.component_names,
                    "goals": "sparse_prior_last_ten_conversion_v2_goals",
                    "assists": "sparse_prior_last_ten_conversion_v2_assists",
                    "defensive_contribution": "duration_conditioned_destination_club_dc_v1",
                },
            )
    if (
        environment_provenance is not None
        and environment_config is not None
        and environment_config.shadow_incumbent
    ):
        shadow = predict_prospective_points(
            con,
            as_of=as_of,
            season=season,
            gw_from=gw_from,
            gw_to=gw_to,
            attacking=attacking,
            appearance=appearance,
            share_signal=share_signal,
            assists=assists,
            player_components=player_components,
            suite=resolved_suite,
            draws=draws,
            base_seed=base_seed,
            max_points=max_points,
            db_path=db_path,
            repo=repo,
            football_environment_primary="disabled",
        )
        prospective_result = replace(prospective_result, shadow_incumbent=shadow)
    return prospective_result


def result_to_record(result: ProspectivePointsResult) -> dict[str, object]:
    """A strict-JSON-serialisable view of the prospective result (provenance + totals + records)."""
    return {
        "schema": "prospective_points_v1/v1",
        "status": "development_only_not_a_production_forecast",
        "label": _DISCLAIMER,
        "provenance": {
            "as_of": result.as_of.isoformat(),
            "season": result.season,
            "gw_from": result.gw_from,
            "gw_to": result.gw_to,
            "monte_carlo_draws": result.draws,
            "points_support_max": result.max_points,
            "base_seed": result.base_seed,
            "roster_size": result.roster_size,
            "fixture_count": result.fixture_count,
            "row_count": len(result.records),
            "attacking_mode": result.attacking_mode,
            "share_signal_kind": result.share_signal_kind,
            "appearance_mode": result.appearance_mode,
            "appearance_prior_rule": result.appearance_prior_rule,
            "assists_mode": result.assists_mode,
            "freshness_cold_start": result.freshness_cold_start,
            "commit_sha": result.commit_sha,
            "worktree_clean": result.worktree_clean,
            "config_sha256": result.config_sha256,
            "archive_sha256": result.archive_sha256,
            "components": result.component_names,
            "player_history": result.player_history_provenance,
            **(
                {"football_environment": result.football_environment_provenance}
                if result.football_environment_provenance is not None
                else {}
            ),
        },
        "player_totals": [
            {
                "code": t.code,
                "position": t.position,
                "team_id": t.team_id,
                "team_code": t.team_code,
                "fixtures": t.fixtures,
                "expected_points": t.expected_points,
                "availability_adjusted_points": t.availability_adjusted_points,
                "availability_status": t.availability_status,
                "cold_start_player": t.cold_start_player,
                "transferred_no_rescale": t.transferred_no_rescale,
            }
            for t in result.player_totals
        ],
        "records": [
            {
                "season": r.season,
                "gw": r.gw,
                "fixture": r.fixture,
                "kickoff_time": r.kickoff_time.isoformat(),
                "code": r.code,
                "position": r.position,
                "team_id": r.team_id,
                "team_code": r.team_code,
                "opponent_team_id": r.opponent_team_id,
                "was_home": r.was_home,
                "expected_points": r.expected_points,
                "expected_bonus": r.expected_bonus,
                "availability_status": r.availability_status,
                "availability_multiplier": r.availability_multiplier,
                "availability_adjusted_points": r.availability_adjusted_points,
                "stage_a_league_average_team": r.stage_a_league_average_team,
                "cold_start_player": r.cold_start_player,
                "transferred_no_rescale": r.transferred_no_rescale,
                "distribution": list(r.distribution),
            }
            for r in result.records
        ],
    }


def build_prospective_artifact(result: ProspectivePointsResult) -> ProspectivePointsArtifact:
    """Build the stable player-gameweek boundary consumed by downstream planning."""
    required = {
        "commit_sha": result.commit_sha,
        "database_sha256": result.archive_sha256,
        "scoring_config_sha256": result.config_sha256,
        "phase2_config_sha256": result.phase2_config_sha256,
        "phase3_config_sha256": result.phase3_config_sha256,
    }
    missing = sorted(name for name, value in required.items() if value is None)
    if missing:
        raise ValueError(f"artifact provenance is incomplete: {', '.join(missing)}")
    if not result.worktree_clean:
        raise ValueError("artifact provenance requires a clean Git worktree")

    players = tuple(
        ArtifactPlayerInput(
            code=player.code,
            web_name=player.web_name,
            position=cast(Literal["GK", "DEF", "MID", "FWD"], player.position),
            team_id=player.team_id,
            team_code=player.team_code,
            now_cost=player.now_cost,
            selected_by_percent=player.selected_by_percent,
            availability_status=player.availability_status,
            chance_of_playing=player.chance_of_playing,
            availability_multiplier=player.availability_multiplier,
            cold_start_player=player.cold_start_player,
            attacking_signal_cold_start=player.attacking_signal_cold_start,
            assist_signal_cold_start=player.assist_signal_cold_start,
            transferred_no_rescale=player.transferred_no_rescale,
        )
        for player in result.players
    )
    fixture_inputs = tuple(
        ArtifactFixtureInput(
            season=record.season,
            gw=record.gw,
            fixture=record.fixture,
            kickoff_time=record.kickoff_time,
            code=record.code,
            expected_bonus=record.expected_bonus,
            distribution=record.distribution,
            stage_a_league_average_team=record.stage_a_league_average_team,
            availability_multiplier=record.availability_multiplier,
        )
        for record in result.records
    )
    rows = build_artifact_rows(
        season=result.season,
        gw_from=result.gw_from,
        gw_to=result.gw_to,
        players=players,
        fixtures=fixture_inputs,
    )
    if result.goal_involvement_parameters is not None:
        event_config = GoalInvolvementConfig.model_validate_json(result.goal_involvement_parameters)
        event_legs: dict[tuple[int, int], list[GoalInvolvementFixture]] = defaultdict(list)
        for record in result.records:
            if record.goal_involvement is None:
                raise ValueError("missing fixture G+A inputs")
            event_legs[record.gw, record.code].append(record.goal_involvement)
        updated_rows = []
        for row in rows:
            legs = event_legs.get((row.gw, row.code), [])
            baseline = gameweek_probability(
                [(leg.probability_zero, leg.probability_one) for leg in legs]
            )
            served, shadow = event_config.probabilities(
                row.position,
                baseline,
                structural_zero=all(leg.probability_appears == 0 for leg in legs),
            )
            updated_rows.append(
                row.model_copy(
                    update={
                        "goal_involvement": GoalInvolvementForecast(
                            probability_ge_2=served,
                            component_probability_ge_2=baseline,
                            shadow_probability_ge_2=shadow,
                        )
                    }
                )
            )
        rows = tuple(updated_rows)
    # The fixture-grain transport (schema version 2). These are the SAME composed distributions the
    # gameweek rows are convolved from, not a second forecast, and the artifact validator proves
    # that by re-convolving them on every read.
    positions = {player.code: player.position for player in players}
    player_fixture_rows = tuple(
        sorted(
            (
                ForecastPlayerFixtureRow(
                    season=record.season,
                    gw=record.gw,
                    fixture=record.fixture,
                    code=record.code,
                    kickoff_time=record.kickoff_time,
                    position=positions[record.code],
                    team_id=record.team_id,
                    team_code=record.team_code,
                    opponent_team_id=record.opponent_team_id,
                    was_home=record.was_home,
                    expected_points=record.expected_points,
                    expected_bonus=record.expected_bonus,
                    distribution=record.distribution,
                    stage_a_league_average_team=record.stage_a_league_average_team,
                    goal_involvement=record.goal_involvement,
                )
                for record in result.records
            ),
            key=lambda row: (row.season, row.fixture, row.code),
        )
    )
    team_fixture_rows = tuple(
        sorted(
            (
                ForecastTeamFixtureRow(
                    season=record.season,
                    gw=record.gw,
                    fixture=record.fixture,
                    kickoff_time=record.kickoff_time,
                    team_id=record.team_id,
                    team_code=record.team_code,
                    opponent_team_id=record.opponent_team_id,
                    was_home=record.was_home,
                    lambda_for=record.lambda_for,
                    lambda_against=record.lambda_against,
                    probability_clean_sheet=record.probability_clean_sheet,
                    goals_for_distribution=record.goals_for_distribution,
                    stage_a_league_average_team=record.stage_a_league_average_team,
                )
                for record in result.team_records
            ),
            key=lambda row: (row.season, row.fixture, row.team_id),
        )
    )
    contracts = {
        "phase2_minutes": ContractIdentity(
            name="phase2_evaluation",
            version=result.phase2_contract_version,
            sha256=cast(str, result.phase2_config_sha256),
        ),
        "phase3_attacking": ContractIdentity(
            name="phase3_evaluation",
            version=result.phase3_contract_version,
            sha256=cast(str, result.phase3_config_sha256),
        ),
        "scoring": ContractIdentity(
            name="scoring_2026_27",
            version=TARGET_RULESET,
            sha256=cast(str, result.config_sha256),
        ),
    }
    component_modes = {
        "appearance_mode": result.appearance_mode,
        "appearance.prior_rule": result.appearance_prior_rule,
        "assists_mode": result.assists_mode,
        "attacking_mode": result.attacking_mode,
        "share_signal_kind": result.share_signal_kind,
        **{f"component.{name}": value for name, value in result.component_names.items()},
    }
    if result.player_components_provenance is not None:
        provenance = result.player_components_provenance
        contracts["player_components"] = ContractIdentity(
            name=provenance["model"], version="1", sha256=provenance["config_sha256"]
        )
        contracts["goal_involvement"] = ContractIdentity(
            name="gameweek_goal_involvement_event_v1",
            version="1",
            sha256=provenance["goal_involvement_config_sha256"],
        )
        component_modes["player_components.model"] = provenance["model"]
        if provenance["model"] == "comet_v3_full_engine":
            component_modes["player_components.gk_bps_residual"] = provenance["gk_bps_residual"]
            component_modes["availability.rule"] = DATED_SUSPENSION_RULE
            component_modes["football_environment.team_engine"] = result.component_names[
                "team_clean_sheet"
            ]
        component_modes["player_components.adoption"] = provenance["scientific_status"]
        component_modes["goal_involvement.serving"] = provenance["serving"]
        if result.goal_involvement_parameters is None:
            raise ValueError("missing bound event-model parameters")
        component_modes["goal_involvement.parameters"] = result.goal_involvement_parameters
    if result.player_history_provenance is not None:
        component_modes["player_history.contract"] = HISTORY_CONTRACT
        component_modes["player_history.provenance"] = canonical_provenance(
            result.player_history_provenance
        )
    if result.football_environment_provenance is not None:
        # Existing manifest contract carries extensible, immutable component provenance.
        # Each fixture reason and exact SDP source version is bound to the artifact hash.
        from fpl.models.sdp_environment import canonical

        component_modes["football_environment.provenance"] = canonical(
            result.football_environment_provenance
        )
        # Legacy arm selector shared by V2 and V3. See team_engine for the serving policy.
        component_modes["football_environment.primary"] = "sdp_v2"
        component_modes["forecast_role"] = "primary"
    manifest = ForecastArtifactManifest(
        schema_version=3 if result.goal_involvement_parameters is not None else 2,
        as_of=result.as_of,
        season=result.season,
        gw_from=result.gw_from,
        gw_to=result.gw_to,
        row_count=len(rows),
        player_fixture_row_count=len(player_fixture_rows),
        team_fixture_row_count=len(team_fixture_rows),
        roster_size=result.roster_size,
        fixture_count=result.fixture_count,
        monte_carlo_draws=result.draws,
        base_seed=result.base_seed,
        fixture_points_support_max=result.max_points,
        freshness_cold_start=result.freshness_cold_start,
        worktree_clean=True,
        commit_sha=cast(str, result.commit_sha),
        database_sha256=cast(str, result.archive_sha256),
        contracts=contracts,
        component_modes=component_modes,
        live_inputs=LiveInputProvenance(
            bootstrap_capture_id=result.bootstrap_capture_id,
            bootstrap_known_at=result.bootstrap_known_at,
            bootstrap_payload_sha256=result.bootstrap_payload_sha256,
            schedule_capture_ids=result.schedule_capture_ids,
            selectable_player_registry_sha256=result.selectable_player_registry_sha256,
        ),
    )
    return ProspectivePointsArtifact(
        manifest=manifest,
        rows=rows,
        player_fixture_rows=player_fixture_rows,
        team_fixture_rows=team_fixture_rows,
    )


def format_top_table(result: ProspectivePointsResult, *, top: int = 20) -> str:
    """A compact human-readable leaderboard of horizon expected points."""
    header = (
        f"=== Prospective full-points xP: {result.season} "
        f"GW{result.gw_from}-{result.gw_to} (DEVELOPMENT ONLY) ==="
    )
    lines = [
        header,
        f"as_of={result.as_of.isoformat()}  roster={result.roster_size}  "
        f"fixtures={result.fixture_count}  rows={len(result.records)}  draws={result.draws}",
        f"attacking={result.attacking_mode}"
        + (f" (share signal: {result.share_signal_kind})" if result.attacking_mode == "v3" else "")
        + f"  appearance={result.appearance_mode}  assists={result.assists_mode}",
        "",
        f"{'code':>7} {'pos':>3} {'tm':>3} {'gws':>3} {'xP':>7} {'xP_adj':>7} {'st':>3}  flags",
    ]
    for t in result.player_totals[:top]:
        flags = []
        if t.cold_start_player:
            flags.append("cold")
        if t.transferred_no_rescale:
            flags.append("transfer")
        lines.append(
            f"{t.code:>7} {t.position:>3} {t.team_code!s:>3} {t.fixtures:>3} "
            f"{t.expected_points:>7.2f} {t.availability_adjusted_points:>7.2f} "
            f"{t.availability_status:>3}  {','.join(flags)}"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Prospective full-points xP over a multi-gameweek horizon (DEVELOPMENT-ONLY)."
    )
    parser.add_argument("--db", type=Path, default=None)
    parser.add_argument(
        "--as-of", default=None, help="ISO 8601 as_of (default: GW1 2026/27 deadline)"
    )
    parser.add_argument("--season", default=DEFAULT_SEASON)
    parser.add_argument("--gw-from", type=int, default=DEFAULT_GW_FROM)
    parser.add_argument("--gw-to", type=int, default=DEFAULT_GW_TO)
    parser.add_argument(
        "--attacking",
        choices=("v1", "v3"),
        default="v3",
        help="attacking-goals component: v3 team-coupled (default) or v1 independent per-player",
    )
    parser.add_argument(
        "--appearance",
        choices=("rostered_decay", "seasonal", "model"),
        default="rostered_decay",
        help=(
            "appearance probability: rostered_decay prior-season rate weighted by rostered"
            " current-season GWs (default, gates passed 2026-11-21), the seasonal"
            " season-boundary calendar fix, or raw model minutes"
        ),
    )
    parser.add_argument(
        "--share-signal",
        choices=("auto", "xg", "threat"),
        default="auto",
        help="team-coupled goal share signal: auto (xG in the xG era, default) / xg / threat",
    )
    parser.add_argument(
        "--assists",
        choices=("coupled", "v1"),
        default="coupled",
        help="assists: coupled team xA-share of assisted goals (default) or independent V1",
    )
    parser.add_argument(
        "--player-components",
        choices=("v3", "trained", "incumbent"),
        default=None,
        help=(
            "defaults to the enabled V3 / frozen production configuration; "
            "incumbent explicitly rolls back"
        ),
    )
    parser.add_argument("--draws", type=int, default=DEFAULT_DRAWS)
    parser.add_argument("--top", type=int, default=20)
    parser.add_argument("--football-environment", choices=("sdp_v2", "disabled"), default=None)
    parser.add_argument(
        "--include-v3-score-evidence",
        action="store_true",
        help="preserve exact joint scores in primary V3 fixture diagnostics",
    )
    parser.add_argument("--sdp-refresh-failure", default=None)
    parser.add_argument("--refresh-report", type=Path, default=None)
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="atomically write the versioned JSONL artifact to this path",
    )
    args = parser.parse_args(argv)
    if args.include_v3_score_evidence and (
        args.player_components not in (None, "v3")
        or args.football_environment == "disabled"
        or args.attacking != "v3"
        or args.assists != "coupled"
    ):
        parser.error(
            "--include-v3-score-evidence requires primary V3 with sdp_v2 and coupled assists"
        )

    if args.include_v3_score_evidence and args.output is None:
        parser.error("--include-v3-score-evidence requires --output to save fixture diagnostics")

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    as_of = datetime.fromisoformat(args.as_of) if args.as_of else GW1_2026_27_DEADLINE
    db_path = args.db or default_db_path()
    repo = repo_root()

    if args.output is not None and not _git_worktree_clean(repo):
        logger.error("refusing artifact output from a dirty Git worktree")
        return 1

    con = connect(db_path, read_only=True)
    try:
        result = predict_prospective_points(
            con,
            as_of=as_of,
            season=args.season,
            gw_from=args.gw_from,
            gw_to=args.gw_to,
            attacking=args.attacking,
            appearance=args.appearance,
            share_signal=args.share_signal,
            assists=args.assists,
            player_components=args.player_components
            or (
                "v3"
                if (config_dir() / V3_PRODUCTION_CONFIG).is_file()
                and load_v3_engine_config(config_dir())[0].enabled
                else ("trained" if load_component_config(config_dir())[0].enabled else "incumbent")
            ),
            draws=args.draws,
            db_path=db_path,
            repo=repo,
            football_environment_primary=args.football_environment,
            sdp_refresh_failure=args.sdp_refresh_failure,
            include_v3_score_evidence=args.include_v3_score_evidence,
        )
    except FreshnessError as exc:
        logger.error(str(exc))
        return 1
    except ValueError as exc:
        if not args.include_v3_score_evidence:
            raise
        parser.error(str(exc))
    finally:
        con.close()

    if args.refresh_report is not None and result.football_environment_provenance is not None:
        receipt = args.refresh_report.read_bytes()
        result.football_environment_provenance["refresh"] = {
            "report_sha256": hashlib.sha256(receipt).hexdigest(),
            "report": json.loads(receipt),
        }
    if args.output is not None:
        if result.shadow_incumbent is not None:
            shadow = build_prospective_artifact(result.shadow_incumbent)
            shadow = replace(
                shadow,
                manifest=shadow.manifest.model_copy(
                    update={
                        "component_modes": {
                            **shadow.manifest.component_modes,
                            "forecast_role": "shadow_incumbent",
                        }
                    }
                ),
            )
            shadow_path = args.output.with_name(args.output.stem + ".shadow-incumbent.jsonl")
            shadow_hash = write_artifact_atomic(shadow_path, shadow, overwrite=False)
            assert result.football_environment_provenance is not None
            result.football_environment_provenance["shadow_incumbent_artifact_sha256"] = shadow_hash
            result.football_environment_provenance["shadow_incumbent_file"] = shadow_path.name
        artifact = build_prospective_artifact(result)
        digest = write_artifact_atomic(
            args.output, artifact, overwrite=result.football_environment_provenance is None
        )
        logger.info(
            "wrote %d player-gameweek rows to %s (sha256=%s)",
            len(artifact.rows),
            args.output,
            digest,
        )
    print(_DISCLAIMER)
    if result.football_environment_provenance is not None:
        print(
            json.dumps(
                {
                    k: result.football_environment_provenance[k]
                    for k in (
                        "selector_counts_team_predictions",
                        "selector_counts_player_fixture_predictions",
                    )
                },
                sort_keys=True,
                default=str,
                allow_nan=False,
            )
        )
        print(
            json.dumps(
                {
                    "health": {
                        k: v
                        for k, v in result.football_environment_provenance["health"].items()
                        if k != "diagnostics"
                    }
                },
                sort_keys=True,
                default=str,
                allow_nan=False,
            )
        )
    print()
    print(format_top_table(result, top=args.top))
    return 0


if __name__ == "__main__":
    sys.exit(main())
