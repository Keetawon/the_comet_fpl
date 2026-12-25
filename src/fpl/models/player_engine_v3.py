"""Player Engine V3: Context-aware minutes, multi-horizon per-90 npxG/xA + explicit penalties,
opponent-pressure DC sub-components (CBI/Tackles/Recoveries), and Joint 22-Player Match Simulator.
"""

from __future__ import annotations

import bisect
import math
import random
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from copy import copy
from dataclasses import dataclass, replace
from typing import Literal

from fpl.models.football_engine_v3 import MatchPredictionV3

_BONUS_SLOTS: tuple[int, int, int] = (3, 2, 1)

GOAL_PTS = {"GK": 10, "DEF": 6, "MID": 5, "FWD": 4}
CS_PTS = {"GK": 4, "DEF": 4, "MID": 1, "FWD": 0}
OPEN_GOAL_BPS = {"GK": 12, "DEF": 12, "MID": 18, "FWD": 24}


@dataclass(frozen=True, slots=True)
class PlayerHistoryObs:
    season: str
    season_idx: int
    gw: int
    fixture: int
    kickoff_ts: float
    code: int
    position: str
    team_code: int
    opponent_code: int
    was_home: bool
    minutes: int
    starts: int
    goals: int
    est_pen_goals: int
    pen_attempts: int
    assists: int
    clean_sheets: int
    goals_conceded: int
    saves: int
    penalties_saved: int
    penalties_missed: int
    own_goals: int
    yellow_cards: int
    red_cards: int
    bps: int
    bonus: int
    npxg: float | None
    xa: float | None
    threat: float | None
    creativity: float | None
    influence: float | None
    cbi: int | None
    tackles: int | None
    recoveries: int | None
    value: int | None
    was_unavailable_zero: bool = False
    starts_observed: bool = True


@dataclass(frozen=True, slots=True)
class DoubtfulRole:
    """Verified doubtful misses in the ongoing injury spell, for paired trials only."""

    fixtures: tuple[int, ...]
    method: Literal["weight", "absence", "full"]


type ReturnRole = tuple[int, int, int] | DoubtfulRole
type GKBpsResidual = Literal["legacy_v1", "saves_only_v2"]


@dataclass(frozen=True, slots=True)
class RosterPlayerTarget:
    code: int
    web_name: str
    position: str
    team_code: int
    cost_tenths: int
    avail_prob: float = 1.0
    live_pen_order: int | None = None
    live_corner_order: int | None = None
    live_fk_order: int | None = None
    prior_pen_order: int | None = None
    prior_corner_order: int | None = None
    prior_fk_order: int | None = None
    midweek_started: bool = False
    midweek_minutes: int = 0
    club_rest_hours: float | None = None
    has_live_status: bool = True


@dataclass(frozen=True, slots=True)
class PlayerV3Hyperparameters:
    min_half_life_matches: float = 4.2
    prior_start_weight: float = 2.2
    long_half_life_days: float = 180.0
    short_half_life_days: float = 55.0
    summer_skill_retention: float = 0.76
    prior_90s_long: float = 4.8
    prior_90s_short: float = 7.5
    primary_pen_share: float = 0.87
    open_play_assist_prob: float = 0.88
    pen_assist_prob: float = 0.66
    dc_cbi_pressure_exp: float = 0.30
    dc_tkl_pressure_exp: float = 0.12
    dc_nb_r: float = 8.5
    gk_saves_pressure_exp: float = 0.35
    bps_sigma: float = 3.55
    gk_bps_residual: GKBpsResidual = "legacy_v1"


@dataclass(frozen=True, slots=True)
class PreparedPlayerState:
    target: RosterPlayerTarget
    raw_healthy_start: float
    healthy_cap: float
    mean_mins_if_start: float
    p_60_if_start: float
    p_sub_if_healthy_bench: float
    mean_mins_if_sub: float
    r_npg_90: float
    r_ast_90: float
    pen_rank_score: float
    r_cbi_90: float
    r_tkl_90: float
    r_rec_90: float
    r_saves_90: float
    r_yc_90: float
    bps_base_90: float


@dataclass(frozen=True, slots=True)
class GoalCredit:
    """One simulated goal, keyed by permanent player codes."""

    minute: int
    penalty: bool
    scorer: int
    assister: int | None


@dataclass(frozen=True, slots=True)
class AttackDraw:
    """One entry per scoreboard goal. None means no player covered that minute."""

    home: tuple[GoalCredit | None, ...]
    away: tuple[GoalCredit | None, ...]


@dataclass(frozen=True, slots=True)
class ScoredPlayer:
    """Read-only input to a paired research calculation after team bonus allocation."""

    code: int
    club: int
    position: str
    entered_after: int
    minutes: int
    before_bonus: int
    bps: int
    points: int
    bonus: int
    involvement: int
    target: RosterPlayerTarget | None = None
    assist_rate: float | None = None


type ScoringObserver = Callable[
    [MatchPredictionV3, int, AttackDraw, tuple[ScoredPlayer, ...]], None
]


@dataclass(frozen=True, slots=True)
class MinuteEvidence:
    """Observed fixture totals across all draws, including absences and unused bench."""

    draws: int
    available_trials: int
    starts: int
    sub_appearances: int
    sixty_plus: int
    total_minutes: int
    starter_minutes: int
    sub_minutes: int


@dataclass(frozen=True, slots=True)
class PlayerPredictionV3:
    code: int
    web_name: str
    position: str
    team_code: int
    expected_points: (
        float  # Conditional on availability (so mult * expected_points == unconditional!)
    )
    expected_bonus: float
    distribution: tuple[float, ...]
    ga_prob_zero: float
    ga_prob_one: float
    prob_appears_if_fit: float


def _price_start_prior(pos: str, cost: int) -> float:
    c = cost / 10.0 if cost > 0 else 5.0
    if pos == "GK":
        if c >= 5.3:
            return 0.86
        if c >= 4.8:
            return 0.65
        if c >= 4.4:
            return 0.32
        return 0.04
    if pos == "DEF":
        if c >= 5.8:
            return 0.84
        if c >= 5.0:
            return 0.68
        if c >= 4.5:
            return 0.44
        return 0.10
    if pos == "MID":
        if c >= 8.5:
            return 0.86
        if c >= 6.8:
            return 0.72
        if c >= 5.5:
            return 0.52
        if c >= 4.8:
            return 0.28
        return 0.08
    if c >= 8.5:
        return 0.86
    if c >= 6.8:
        return 0.68
    if c >= 5.5:
        return 0.44
    return 0.10


def _price_npg_prior_90(pos: str, cost: int) -> float:
    c = cost / 10.0 if cost > 0 else 5.0
    if pos == "GK":
        return 0.0005
    if pos == "DEF":
        return 0.032 + min(0.030, max(0.0, (c - 4.5) * 0.010))
    if pos == "MID":
        return 0.095 + max(0.0, (c - 5.0) * 0.068)
    return 0.28 + max(0.0, (c - 5.5) * 0.062)


def _price_ast_prior_90(pos: str, cost: int) -> float:
    c = cost / 10.0 if cost > 0 else 5.0
    if pos == "GK":
        return 0.005
    if pos == "DEF":
        return 0.048 + min(0.055, max(0.0, (c - 4.5) * 0.022))
    if pos == "MID":
        return 0.125 + max(0.0, (c - 5.0) * 0.050)
    return 0.135 + max(0.0, (c - 5.5) * 0.024)


def _scale_odds_to_sum(raw_probs: list[float], caps: list[float], target_sum: float) -> list[float]:
    active = [i for i, p in enumerate(raw_probs) if p > 1e-6 and caps[i] > 1e-6]
    if not active:
        return [0.0] * len(raw_probs)
    max_possible = sum(caps[i] for i in active)
    if max_possible <= target_sum:
        out = [0.0] * len(raw_probs)
        for i in active:
            out[i] = caps[i]
        return out

    odds = [
        min(0.992, max(1e-5, raw_probs[i])) / (1.0 - min(0.992, max(1e-5, raw_probs[i])))
        for i in range(len(raw_probs))
    ]
    lo, hi = 0.01, 200.0
    for _ in range(20):
        mid = 0.5 * (lo + hi)
        s = 0.0
        for i in active:
            p = (mid * odds[i]) / (1.0 + mid * odds[i])
            s += min(caps[i], p)
        if s < target_sum:
            lo = mid
        else:
            hi = mid
    kappa = 0.5 * (lo + hi)
    out = [0.0] * len(raw_probs)
    for i in active:
        p = (kappa * odds[i]) / (1.0 + kappa * odds[i])
        out[i] = min(caps[i], p)
    return out


def _sample_gamma_int(rng: random.Random, mean: float, r: float) -> int:
    if mean <= 0.002:
        return 0
    lam = rng.gammavariate(r, mean / r)
    if lam <= 0.0:
        return 0
    if lam < 12.0:
        bound = math.exp(-lam)
        k = 0
        prod = rng.random()
        while prod > bound:
            k += 1
            prod *= rng.random()
        return k
    return max(0, round(rng.gauss(lam, math.sqrt(lam))))


_DEFAULT_PL_V3_PARAMS = PlayerV3Hyperparameters()


def _on_pitch(entered_after: int, minutes: int, goal_minute: int) -> bool:
    """A change after minute t gives minute t to the starter and t+1 to the substitute."""
    return entered_after < goal_minute <= entered_after + minutes


def _check_lineup(
    intervals: list[tuple[int, int, int]],
    states: list[PreparedPlayerState],
    available: list[bool],
) -> None:
    """Verify continuous eleven-player coverage, including the goalkeeper, on each draw."""
    if not 11 <= len(intervals) <= 16:
        raise ValueError("invalid lineup size")
    used: set[int] = set()
    starters = keepers = 0
    exits: list[tuple[int, bool]] = []
    entries: list[tuple[int, bool]] = []
    for i, after, minutes in intervals:
        if (
            type(i) is not int
            or not 0 <= i < len(states)
            or i in used
            or not available[i]
            or type(after) is not int
            or type(minutes) is not int
            or after < 0
            or minutes <= 0
            or after + minutes > 90
        ):
            raise ValueError("invalid lineup player or interval")
        used.add(i)
        keeper = states[i].target.position == "GK"
        if after:
            if after + minutes != 90:
                raise ValueError("incomplete lineup replacement")
            entries.append((after, keeper))
        else:
            starters += 1
            keepers += int(keeper)
            if minutes < 90:
                exits.append((minutes, keeper))
    if starters != 11 or keepers != 1 or sorted(entries) != sorted(exits):
        raise ValueError("unpaired lineup or missing goalkeeper")


class PlayerEngineV3:
    """Point-in-time FPL Player Points Engine with exact availability-conditioned PMF output."""

    def __init__(self, params: PlayerV3Hyperparameters = _DEFAULT_PL_V3_PARAMS) -> None:
        self.params = params
        self._by_code: dict[int, list[PlayerHistoryObs]] = {}
        self._npxg_scale = 1.0
        self._xa_scale = 1.0
        self._threat_to_npg_pos: dict[str, float] = {
            "GK": 0.001,
            "DEF": 0.0067,
            "MID": 0.0094,
            "FWD": 0.0112,
        }
        self._creativity_to_ast_pos: dict[str, float] = {
            "GK": 0.008,
            "DEF": 0.0072,
            "MID": 0.0085,
            "FWD": 0.0125,
        }
        self._pos_cbi_90: dict[str, float] = {"GK": 0.4, "DEF": 6.4, "MID": 2.6, "FWD": 1.2}
        self._pos_tkl_90: dict[str, float] = {"GK": 0.05, "DEF": 1.85, "MID": 2.05, "FWD": 0.90}
        self._pos_rec_90: dict[str, float] = {"GK": 6.5, "DEF": 4.2, "MID": 5.1, "FWD": 2.4}
        self._target_season = "2026-27"
        self._target_season_idx = 5
        self._cutoff_ts = 0.0

    def fit(
        self,
        history: Sequence[PlayerHistoryObs],
        *,
        target_season: str,
        target_season_idx: int,
        cutoff_ts: float,
    ) -> None:
        self._target_season = target_season
        self._target_season_idx = target_season_idx
        self._cutoff_ts = cutoff_ts

        by_code: dict[int, list[PlayerHistoryObs]] = defaultdict(list)
        tot_npg = tot_npxg = 0.0
        tot_ast = tot_xa = 0.0
        npg_thr_pos: dict[str, float] = defaultdict(float)
        thr_pos: dict[str, float] = defaultdict(float)
        ast_cre_pos: dict[str, float] = defaultdict(float)
        cre_pos: dict[str, float] = defaultdict(float)

        cbi_sum: dict[str, float] = defaultdict(float)
        tkl_sum: dict[str, float] = defaultdict(float)
        rec_sum: dict[str, float] = defaultdict(float)
        dc_90s: dict[str, float] = defaultdict(float)

        for r in history:
            if r.kickoff_ts >= cutoff_ts:
                continue
            by_code[r.code].append(r)
            if r.minutes <= 0:
                continue
            m90 = r.minutes / 90.0
            npg = max(0, r.goals - r.est_pen_goals)
            if r.npxg is not None:
                tot_npg += npg
                tot_npxg += r.npxg
            if r.xa is not None:
                tot_ast += r.assists
                tot_xa += r.xa
            if r.threat is not None and r.threat > 0.0:
                npg_thr_pos[r.position] += npg
                thr_pos[r.position] += r.threat
            if r.creativity is not None and r.creativity > 0.0:
                ast_cre_pos[r.position] += r.assists
                cre_pos[r.position] += r.creativity
            if r.cbi is not None and r.tackles is not None and r.recoveries is not None:
                cbi_sum[r.position] += r.cbi
                tkl_sum[r.position] += r.tackles
                rec_sum[r.position] += r.recoveries
                dc_90s[r.position] += m90

        for code in by_code:
            by_code[code].sort(key=lambda x: (x.kickoff_ts, x.fixture))
        self._by_code = dict(by_code)

        if tot_npxg > 20.0:
            self._npxg_scale = tot_npg / tot_npxg
        if tot_xa > 20.0:
            self._xa_scale = tot_ast / tot_xa
        for pos in ("DEF", "MID", "FWD"):
            if thr_pos[pos] > 500.0:
                self._threat_to_npg_pos[pos] = npg_thr_pos[pos] / thr_pos[pos]
            if cre_pos[pos] > 500.0:
                self._creativity_to_ast_pos[pos] = ast_cre_pos[pos] / cre_pos[pos]
        for pos in ("GK", "DEF", "MID", "FWD"):
            if dc_90s[pos] > 30.0:
                self._pos_cbi_90[pos] = cbi_sum[pos] / dc_90s[pos]
                self._pos_tkl_90[pos] = tkl_sum[pos] / dc_90s[pos]
                self._pos_rec_90[pos] = rec_sum[pos] / dc_90s[pos]

    def _recent_lineup_sides(
        self, team_code: int
    ) -> list[tuple[tuple[int, int, int], list[PlayerHistoryObs]]]:
        """Shared cutoff window for starter roles and observed substitute minutes."""
        fixtures: dict[int, list[PlayerHistoryObs]] = defaultdict(list)
        for rows in self._by_code.values():
            for r in rows:
                if (
                    r.season == self._target_season
                    and r.team_code == team_code
                    and r.kickoff_ts < self._cutoff_ts
                ):
                    fixtures[r.fixture].append(r)
        selected: list[tuple[tuple[int, int, int], list[PlayerHistoryObs]]] = []
        for side in sorted(
            fixtures.values(), key=lambda rows: (rows[0].kickoff_ts, rows[0].fixture), reverse=True
        ):
            if (
                len({r.code for r in side}) != len(side)
                or len({(r.gw, r.kickoff_ts, r.opponent_code, r.was_home) for r in side}) != 1
                or side[0].opponent_code in (0, team_code)
                or any(not r.starts_observed or r.starts not in (0, 1) for r in side)
            ):
                continue
            roles = [r.position for r in side if r.starts]
            shape = (roles.count("DEF"), roles.count("MID"), roles.count("FWD"))
            if len(roles) == 11 and roles.count("GK") == 1 and sum(shape) == 10:
                selected.append((shape, side))
                if len(selected) == 5:
                    break
        return selected

    def recent_lineup_shapes(self, team_code: int) -> tuple[tuple[int, int, int], ...]:
        """Newest five observed starting XIs by FPL position, preserving repetitions."""
        return tuple(shape for shape, _ in self._recent_lineup_sides(team_code))

    def recent_cameo_lengths(self, team_code: int) -> tuple[int, ...]:
        """Observed outfield substitute minutes in the same window, newest side first."""
        return tuple(
            obs.minutes
            for _, side in self._recent_lineup_sides(team_code)
            for obs in sorted(side, key=lambda r: r.code)
            if obs.starts == 0 and obs.position in ("DEF", "MID", "FWD") and 1 <= obs.minutes <= 30
        )

    def _prepare_club_roster(
        self, roster: Sequence[RosterPlayerTarget], *, doubtful: DoubtfulRole | None = None
    ) -> list[PreparedPlayerState]:
        p = self.params
        ln2 = math.log(2.0)
        prepared: list[PreparedPlayerState] = []
        if doubtful is not None and len(roster) != 1:
            raise ValueError("doubtful evidence must be scoped to one returning player")

        for t in roster:
            hist = self._by_code.get(t.code, [])
            curr_club_rows = [
                r
                for r in hist
                if r.season_idx == self._target_season_idx and r.team_code == t.team_code
            ]
            prior_szn_rows = [r for r in hist if r.season_idx == self._target_season_idx - 1]
            linked: tuple[int, ...] = ()
            if doubtful is not None:
                linked = self._verified_doubtful_tail(t, hist, doubtful)

            consec_healthy_zeros = 0
            consec_injured_zeros = 0
            for r in reversed(curr_club_rows):
                if r.minutes == 0:
                    if r.was_unavailable_zero or (
                        doubtful is not None and doubtful.method != "weight" and r.fixture in linked
                    ):
                        consec_injured_zeros += 1
                    else:
                        consec_healthy_zeros += 1
                else:
                    break

            healthy_weights: list[tuple[float, int, int]] = []
            for idx_r, r in enumerate(curr_club_rows):
                started_flag = 1 if (r.starts > 0 or r.minutes >= 60) else 0
                censor = (
                    0.08
                    if r.minutes == 0 and (r.was_unavailable_zero or r.fixture in linked)
                    else 1.0
                )
                recency_steps = len(curr_club_rows) - 1 - idx_r
                w = censor * math.exp(-ln2 * recency_steps / p.min_half_life_matches)
                healthy_weights.append((w, started_flag, r.minutes))

            w_curr = math.fsum(x[0] for x in healthy_weights)
            s_curr = (
                math.fsum(x[0] * x[1] for x in healthy_weights) / w_curr if w_curr > 0.0 else 0.0
            )

            prior_apps = sum(1 for r in prior_szn_rows if r.minutes > 0)
            prior_price_s = _price_start_prior(t.position, t.cost_tenths)
            if prior_apps >= 5 and len(prior_szn_rows) >= 8:
                prior_s = sum(1 for r in prior_szn_rows if (r.starts > 0 or r.minutes >= 60)) / len(
                    prior_szn_rows
                )
                same_club_prior = any(r.team_code == t.team_code for r in prior_szn_rows[-3:])
                s_anchor = (
                    (0.72 * prior_s + 0.28 * prior_price_s)
                    if same_club_prior
                    else (0.45 * prior_s + 0.55 * prior_price_s)
                )
            else:
                s_anchor = prior_price_s

            if consec_healthy_zeros >= 2 and not (t.midweek_started or t.midweek_minutes >= 20):
                absence_mult = 0.42 ** min(5, consec_healthy_zeros - 1)
                sub_absence_mult = 0.50 ** min(5, consec_healthy_zeros - 1)
            elif consec_injured_zeros >= 3 and not t.midweek_started:
                absence_mult = 0.82
                sub_absence_mult = 1.0
            else:
                absence_mult = 1.0
                sub_absence_mult = 1.0

            eff_prior_w = p.prior_start_weight / (1.0 + 0.60 * len(curr_club_rows))
            p_healthy_start = (
                absence_mult
                * (w_curr * s_curr + eff_prior_w * s_anchor)
                / max(1e-6, w_curr + eff_prior_w)
            )

            if t.midweek_started or t.midweek_minutes >= 30:
                if w_curr < 1.2 and s_anchor >= 0.55:
                    p_healthy_start = max(p_healthy_start, 0.78 * s_anchor + 0.15)
                if (
                    t.midweek_minutes >= 85
                    and t.club_rest_hours is not None
                    and t.club_rest_hours < 84.0
                    and t.position in ("MID", "FWD")
                ):
                    p_healthy_start *= 0.94

            recent_healthy = [
                r
                for r in curr_club_rows
                if not (
                    r.minutes == 0
                    and (
                        r.was_unavailable_zero
                        or (
                            doubtful is not None
                            and doubtful.method == "full"
                            and r.fixture in linked
                        )
                    )
                )
            ]
            if (
                t.position == "GK"
                and len(recent_healthy) >= 2
                and all(r.minutes >= 85 for r in recent_healthy[-2:])
            ):
                p_healthy_start = max(p_healthy_start, 0.965)
            elif len(recent_healthy) >= 4 and all(r.minutes >= 70 for r in recent_healthy[-4:]):
                p_healthy_start = max(p_healthy_start, 0.935)

            raw_healthy = max(0.001, min(0.985, p_healthy_start))
            h_cap = 0.985 if t.position == "GK" else 0.965

            start_obs = [
                r.minutes for r in hist[-18:] if (r.starts > 0 or r.minutes >= 60) and r.minutes > 0
            ]
            pos_m_start = {"GK": 89.8, "DEF": 86.2, "MID": 80.2, "FWD": 79.0}[t.position]
            mean_m_start = (math.fsum(start_obs) + 3.0 * pos_m_start) / (len(start_obs) + 3.0)
            mean_m_start = max(61.0, min(90.0, mean_m_start))
            p60_start = {
                "GK": 0.992,
                "DEF": min(0.97, 0.78 + 0.0020 * mean_m_start),
                "MID": min(0.95, 0.58 + 0.0040 * mean_m_start),
                "FWD": min(0.94, 0.55 + 0.0042 * mean_m_start),
            }[t.position]

            bench_obs = [
                r.minutes
                for r in hist[-18:]
                if r.starts == 0
                and r.minutes < 55
                and not (r.minutes == 0 and r.was_unavailable_zero)
            ]
            pos_p_sub = {"GK": 0.012, "DEF": 0.15, "MID": 0.34, "FWD": 0.40}[t.position]
            cameos = [m for m in bench_obs if m > 0]
            p_sub_bench = (len(cameos) + 4.0 * pos_p_sub) / (len(bench_obs) + 4.0)
            p_sub_bench = sub_absence_mult * max(0.005, min(0.72, p_sub_bench))
            mean_m_sub = (math.fsum(cameos) + 3.0 * 19.5) / (len(cameos) + 3.0)

            npg_long_num = npg_long_90 = npg_short_num = npg_short_90 = 0.0
            ast_long_num = ast_long_90 = ast_short_num = ast_short_90 = 0.0
            pen_score_witnessed = 0.0
            cbi_num = tkl_num = rec_num = dc_90 = 0.0
            inf_num = cre_num = ict_90 = 0.0
            sv_num = sv_90 = yc_num = yc_90 = 0.0
            bps_res_num = bps_res_90 = 0.0

            for r in hist:
                if r.minutes <= 0:
                    continue
                if r.season_idx < self._target_season_idx - 1 and r.team_code != t.team_code:
                    continue
                m90 = r.minutes / 90.0
                age_days = max(0.0, (self._cutoff_ts - r.kickoff_ts) / 86_400.0)
                szns_ago = max(0, self._target_season_idx - r.season_idx)
                szn_disc = p.summer_skill_retention**szns_ago

                w_long = math.exp(-ln2 * age_days / p.long_half_life_days) * szn_disc
                w_short = math.exp(-ln2 * age_days / p.short_half_life_days) * (0.55**szns_ago)

                npg = max(0.0, float(r.goals - r.est_pen_goals))
                thr_sig = (r.threat or 0.0) * self._threat_to_npg_pos[t.position]
                if r.npxg is not None:
                    npxg_sig = r.npxg * self._npxg_scale
                    sig_long_g = 0.74 * npxg_sig + 0.14 * thr_sig + 0.12 * npg
                    sig_short_g = 0.65 * npxg_sig + 0.35 * thr_sig
                else:
                    sig_long_g = 0.60 * thr_sig + 0.40 * npg
                    sig_short_g = 0.70 * thr_sig + 0.30 * npg

                npg_long_num += w_long * sig_long_g
                npg_long_90 += w_long * m90
                npg_short_num += w_short * sig_short_g
                npg_short_90 += w_short * m90

                cre_sig = (r.creativity or 0.0) * self._creativity_to_ast_pos[t.position]
                if r.xa is not None:
                    xa_sig = r.xa * self._xa_scale
                    sig_long_a = 0.72 * xa_sig + 0.18 * cre_sig + 0.10 * r.assists
                    sig_short_a = 0.62 * xa_sig + 0.38 * cre_sig
                else:
                    sig_long_a = 0.65 * cre_sig + 0.35 * r.assists
                    sig_short_a = 0.72 * cre_sig + 0.28 * r.assists

                ast_long_num += w_long * sig_long_a
                ast_long_90 += w_long * m90
                ast_short_num += w_short * sig_short_a
                ast_short_90 += w_short * m90

                if r.pen_attempts > 0 and r.team_code == t.team_code:
                    w_pen = math.exp(-ln2 * age_days / 130.0) * (0.65**szns_ago)
                    pen_score_witnessed += 4.2 * w_pen * r.pen_attempts

                w_dc = math.exp(-ln2 * age_days / 95.0) * (0.75**szns_ago)
                if r.cbi is not None and r.tackles is not None and r.recoveries is not None:
                    cbi_num += w_dc * r.cbi
                    tkl_num += w_dc * r.tackles
                    rec_num += w_dc * r.recoveries
                    dc_90 += w_dc * m90

                if r.influence is not None and r.creativity is not None:
                    inf_num += w_dc * r.influence
                    cre_num += w_dc * r.creativity
                    ict_90 += w_dc * m90

                if t.position == "GK":
                    sv_num += w_dc * r.saves
                    sv_90 += w_dc * m90

                yc_num += w_long * r.yellow_cards
                yc_90 += w_long * m90

                g_open = max(0, r.goals - r.est_pen_goals)
                pen_bps = (
                    12 * r.est_pen_goals
                    if r.season in ("2025-26", "2026-27")
                    else OPEN_GOAL_BPS[t.position] * r.est_pen_goals
                )
                exact_ev_bps = (
                    (6 if r.minutes >= 60 else 3)
                    + OPEN_GOAL_BPS[t.position] * g_open
                    + pen_bps
                    + 9 * r.assists
                    + (
                        12
                        if r.minutes >= 60 and r.clean_sheets > 0 and t.position in ("GK", "DEF")
                        else 0
                    )
                    - (4 * r.goals_conceded if t.position in ("GK", "DEF") else 0)
                    + 7 * r.penalties_saved
                    - 6 * r.penalties_missed
                    - 6 * r.own_goals
                    - 3 * r.yellow_cards
                    - 9 * r.red_cards
                )
                if r.cbi is not None and r.tackles is not None and r.recoveries is not None:
                    if t.position == "GK" and p.gk_bps_residual == "saves_only_v2":
                        # The keeper simulation only adds back the BPS from saves.
                        dc_ev_bps = 1.90 * r.saves
                    else:
                        u_cbi = 3 if r.season >= "2026-27" else 2
                        dc_ev_bps = (
                            (r.cbi // u_cbi)
                            + 1.12 * r.tackles
                            + 1.70 * (r.recoveries // 3)
                            + 1.90 * r.saves
                        )
                    rem_bps = r.bps - exact_ev_bps - dc_ev_bps
                    bps_res_num += w_dc * rem_bps
                    bps_res_90 += w_dc * m90

            pos_prior_mult = 2.4 if t.position == "DEF" else 1.0
            p_long_g = p.prior_90s_long * pos_prior_mult
            p_short_g = p.prior_90s_short * (1.8 if t.position == "DEF" else 1.0)
            mu0_g = _price_npg_prior_90(t.position, t.cost_tenths)
            r_long_g = (npg_long_num + p_long_g * mu0_g) / (npg_long_90 + p_long_g)
            r_npg_90 = (npg_short_num + p_short_g * r_long_g) / (npg_short_90 + p_short_g)
            if t.live_fk_order == 1 or (t.live_fk_order is None and t.prior_fk_order == 1):
                r_npg_90 *= 1.05

            p_long_a = p.prior_90s_long * (1.5 if t.position == "DEF" else 1.0)
            p_short_a = p.prior_90s_short * (1.3 if t.position == "DEF" else 1.0)
            mu0_a = _price_ast_prior_90(t.position, t.cost_tenths)
            r_long_a = (ast_long_num + p_long_a * mu0_a) / (ast_long_90 + p_long_a)
            r_ast_90 = (ast_short_num + p_short_a * r_long_a) / (ast_short_90 + p_short_a)
            if t.live_corner_order == 1 or (
                t.live_corner_order is None and t.prior_corner_order == 1
            ):
                r_ast_90 *= 1.09

            pen_rank = pen_score_witnessed
            if t.live_pen_order == 1:
                pen_rank += 5.5
            elif t.live_pen_order == 2:
                pen_rank += 2.2
            elif t.live_pen_order == 3:
                pen_rank += 0.9
            elif t.live_pen_order is None:
                if t.prior_pen_order == 1:
                    pen_rank += 2.4
                elif t.prior_pen_order == 2:
                    pen_rank += 1.0
            if t.position in ("FWD", "MID"):
                pen_rank += 0.55 * r_npg_90 + 0.004 * max(0, t.cost_tenths - 50)

            inf_90 = inf_num / ict_90 if ict_90 > 0.5 else 15.0
            cre_90 = cre_num / ict_90 if ict_90 > 0.5 else 10.0
            inf_ratio = max(
                0.65,
                min(
                    1.45,
                    inf_90 / {"GK": 18.0, "DEF": 17.5, "MID": 16.0, "FWD": 15.0}[t.position],
                ),
            )

            cbi_prior = self._pos_cbi_90[t.position] * inf_ratio
            tkl_prior = self._pos_tkl_90[t.position] * (inf_ratio**0.5)
            rec_prior = self._pos_rec_90[t.position]

            r_cbi_90 = (cbi_num + 4.0 * cbi_prior) / (dc_90 + 4.0)
            r_tkl_90 = (tkl_num + 4.0 * tkl_prior) / (dc_90 + 4.0)
            r_rec_90 = (rec_num + 4.0 * rec_prior) / (dc_90 + 4.0)
            r_saves_90 = (sv_num + 4.0 * 2.85) / (sv_90 + 4.0) if t.position == "GK" else 0.0
            r_yc_90 = (yc_num + 5.0 * 0.14) / (yc_90 + 5.0)

            if bps_res_90 > 0.5:
                bps_base_90 = (bps_res_num + 5.0 * (0.14 * cre_90)) / (bps_res_90 + 5.0)
            else:
                bps_base_90 = 0.14 * cre_90

            prepared.append(
                PreparedPlayerState(
                    target=t,
                    raw_healthy_start=raw_healthy,
                    healthy_cap=h_cap,
                    mean_mins_if_start=mean_m_start,
                    p_60_if_start=p60_start,
                    p_sub_if_healthy_bench=p_sub_bench,
                    mean_mins_if_sub=mean_m_sub,
                    r_npg_90=max(0.0005, r_npg_90),
                    r_ast_90=max(0.0005, r_ast_90),
                    pen_rank_score=pen_rank,
                    r_cbi_90=max(0.05, r_cbi_90),
                    r_tkl_90=max(0.02, r_tkl_90),
                    r_rec_90=max(0.10, r_rec_90),
                    r_saves_90=r_saves_90,
                    r_yc_90=max(0.01, min(0.45, r_yc_90)),
                    bps_base_90=bps_base_90,
                )
            )
        return prepared

    def _verified_doubtful_tail(
        self, t: RosterPlayerTarget, hist: list[PlayerHistoryObs], role: DoubtfulRole
    ) -> tuple[int, ...]:
        """Verify the proposed history edit independently of the raw status linkage."""
        fs = role.fixtures
        if (
            not fs
            or type(fs) is not tuple
            or t.avail_prob != 1
            or role.method not in ("weight", "absence", "full")
            or any(type(f) is not int or f <= 0 for f in fs)
            or len(set(fs)) != len(fs)
        ):
            raise ValueError("invalid doubtful role")
        season = [r for r in hist if r.season == self._target_season]
        start = next((i for i, r in enumerate(season) if r.fixture == fs[0]), len(season))
        tail = season[start:]
        if (
            len(tail) <= len(fs)
            or tuple(r.fixture for r in tail[: len(fs)]) != fs
            or any(
                r.starts
                or r.minutes
                or not r.starts_observed
                or r.team_code != t.team_code
                or r.season_idx != self._target_season_idx
                or r.was_unavailable_zero != (i >= len(fs))
                for i, r in enumerate(tail)
            )
        ):
            raise ValueError("doubtful misses must precede verified unavailable zeros")
        return fs

    def _return_state(
        self, state: PreparedPlayerState, fixtures: ReturnRole
    ) -> PreparedPlayerState:
        """Recompute only the lineup start input through a verified pre-injury fixture."""
        t = state.target
        if isinstance(fixtures, DoubtfulRole):
            adjusted = self._prepare_club_roster([t], doubtful=fixtures)[0]
            return replace(state, raw_healthy_start=adjusted.raw_healthy_start)
        history = self._by_code.get(t.code, [])
        season = [r for r in history if r.season == self._target_season]
        if (
            t.avail_prob != 1.0
            or type(fixtures) is not tuple
            or len(fixtures) != 3
            or any(type(f) is not int or f <= 0 for f in fixtures)
            or len(set(fixtures)) != 3
        ):
            raise ValueError("invalid return role history")
        end = next((i + 1 for i, r in enumerate(season) if r.fixture == fixtures[-1]), 0)
        recent = season[end - 3 : end]
        if (
            end < 3
            or tuple(r.fixture for r in recent) != fixtures
            or any(not r.starts_observed for r in recent)
            or any(r.team_code != t.team_code for r in season[end - 3 :])
            or any(r.minutes or r.starts for r in season[end:])
        ):
            raise ValueError("return role requires three observed matches and no later appearance")
        # No refit. Read a private history prefix without changing the live engine, order,
        # eligible substitutes, team model or any other field used by the simulation.
        prefix = copy(self)
        prefix._by_code = {t.code: history[: history.index(recent[-1]) + 1]}
        prior = prefix._prepare_club_roster([t])[0]
        return replace(state, raw_healthy_start=prior.raw_healthy_start)

    def simulate_fixture(
        self,
        *,
        match_pred: MatchPredictionV3,
        home_roster: Sequence[RosterPlayerTarget],
        away_roster: Sequence[RosterPlayerTarget],
        seed: int,
        draws: int = 1600,
        max_points: int = 33,
        coherent_exposure: bool = False,
        paired_trials: bool = False,
        minute_evidence: dict[int, MinuteEvidence] | None = None,
        attack_evidence: list[AttackDraw] | None = None,
        scoring_observer: ScoringObserver | None = None,
        paired_lineups: bool = False,
        lineup_diagnostics: dict[int, dict[str, float]] | None = None,
        cameo_timing: bool = False,
        single_forward: bool = False,
        forward_subs: bool = False,
        forward_pool: bool = False,
        return_roles: Mapping[int, ReturnRole] | None = None,
    ) -> dict[int, PlayerPredictionV3]:
        """Jointly simulate all players across both clubs in a fixture.

        Uses coin-flip availability conditioning so:
        - Ruled-out (`avail_prob == 0`) & doubtful (`0 < avail_prob < 1`) absences reallocate
          minutes, goals, penalties, assists, and BPS accurately to active teammates.
        - Each player's returned `distribution` is conditional on being fit (`avail_ok == True`),
          so downstream `availability_multiplier * expected_points` equals exact unconditional xP
          with zero double-discounting.

        The V3.1 exposure shadow shares each goal minute across both clubs. Only
        paired_lineups links outgoing players to replacements. The default retains
        the original exposure draws and seeded results.

        Pass a fresh `minute_evidence` dictionary per fixture to observe every player's
        simulated minutes, including zero available trials. These are raw counts before
        conditioning on availability. An empty attack_evidence list records goal
        assignments in draw order with coherent exposure. Neither consumes draws.
        """
        if attack_evidence is not None and (
            not coherent_exposure or not isinstance(attack_evidence, list) or attack_evidence
        ):
            raise ValueError("attack evidence requires coherent exposure and a fresh list")
        if scoring_observer is not None and attack_evidence is None:
            raise ValueError("scoring observer requires attack evidence")
        observed: list[AttackDraw] = []
        if forward_pool and not forward_subs:
            raise ValueError("forward pool requires forward subs")
        if forward_subs and not single_forward:
            raise ValueError("forward subs require single forward selection")
        if single_forward and not (paired_lineups and cameo_timing):
            raise ValueError("single forward selection requires paired lineups and cameo timing")
        if cameo_timing and not paired_lineups:
            raise ValueError("cameo timing requires paired lineups")
        if paired_lineups and not (paired_trials and coherent_exposure):
            raise ValueError("paired lineups require paired trials and coherent exposure")
        if lineup_diagnostics is not None and (not paired_lineups or lineup_diagnostics):
            raise ValueError("lineup diagnostics require paired lineups and an empty dictionary")
        p = self.params
        rng = random.Random(seed)
        rand = rng.random
        gauss = rng.gauss

        pos_ord = {"GK": 0, "DEF": 1, "MID": 2, "FWD": 3}
        h_states = sorted(
            self._prepare_club_roster(home_roster),
            key=lambda s: (pos_ord[s.target.position], -s.raw_healthy_start, s.target.code),
        )
        a_states = sorted(
            self._prepare_club_roster(away_roster),
            key=lambda s: (pos_ord[s.target.position], -s.raw_healthy_start, s.target.code),
        )

        all_states = h_states + a_states
        n_h = len(h_states)
        n_tot = len(all_states)

        if return_roles is not None and (
            not forward_pool
            or not return_roles
            or any(type(code) is not int or code <= 0 for code in return_roles)
            or not return_roles.keys() <= {s.target.code for s in all_states}
        ):
            raise ValueError("return roles require identified players and the forward pool")

        if paired_lineups:
            from fpl.models.v31_lineup import ClubLineup

            if (
                len({s.target.code for s in all_states}) != n_tot
                or any(s.target.team_code != match_pred.home_code for s in h_states)
                or any(s.target.team_code != match_pred.away_code for s in a_states)
                or match_pred.home_code == match_pred.away_code
                or match_pred.season != self._target_season
            ):
                raise ValueError("lineup roster identity mismatch")

            def lineup(states: list[PreparedPlayerState], club: int) -> ClubLineup:
                shapes = self.recent_lineup_shapes(club)
                if return_roles:
                    states = [
                        self._return_state(s, return_roles[s.target.code])
                        if s.target.code in return_roles
                        else s
                        for s in states
                    ]
                if single_forward:
                    return ClubLineup(
                        states,
                        shapes,
                        cameo_lengths=self.recent_cameo_lengths(club),
                        single_forward=True,
                        forward_subs=forward_subs,
                        forward_pool=forward_pool,
                    )
                if cameo_timing:
                    return ClubLineup(states, shapes, cameo_lengths=self.recent_cameo_lengths(club))
                return ClubLineup(states, shapes)

            h_lineup = lineup(h_states, match_pred.home_code)
            a_lineup = lineup(a_states, match_pred.away_code)

        # Pre-compute unconditional lineup probabilities for the deterministic avail in {0, 1} case
        def solve_club_lineup(
            states_slice: list[PreparedPlayerState], avail_flags: list[bool]
        ) -> tuple[list[float], list[float]]:
            if paired_lineups:
                return [], []
            m = len(states_slice)
            gk_i = [i for i in range(m) if states_slice[i].target.position == "GK"]
            out_i = [i for i in range(m) if states_slice[i].target.position != "GK"]
            gk_p = _scale_odds_to_sum(
                [states_slice[i].raw_healthy_start if avail_flags[i] else 0.0 for i in gk_i],
                [states_slice[i].healthy_cap if avail_flags[i] else 0.0 for i in gk_i],
                target_sum=1.0,
            )
            out_p = _scale_odds_to_sum(
                [states_slice[i].raw_healthy_start if avail_flags[i] else 0.0 for i in out_i],
                [states_slice[i].healthy_cap if avail_flags[i] else 0.0 for i in out_i],
                target_sum=10.0,
            )
            p_st = [0.0] * m
            for k, i in enumerate(gk_i):
                p_st[i] = gk_p[k]
            for k, i in enumerate(out_i):
                p_st[i] = out_p[k]
            exp_subs = sum(
                (1.0 - p_st[i]) * states_slice[i].p_sub_if_healthy_bench
                for i in out_i
                if avail_flags[i]
            )
            sub_scale = min(1.35, 3.65 / exp_subs) if exp_subs > 0.2 else 1.0
            p_sb = [
                (
                    states_slice[i].p_sub_if_healthy_bench
                    * (1.0 if states_slice[i].target.position == "GK" else sub_scale)
                )
                if avail_flags[i]
                else 0.0
                for i in range(m)
            ]
            return p_st, [min(0.75, v) for v in p_sb]

        h_has_doubtful = any(0.0 < s.target.avail_prob < 1.0 for s in h_states)
        a_has_doubtful = any(0.0 < s.target.avail_prob < 1.0 for s in a_states)
        h_base_flags = [s.target.avail_prob > 0.0 for s in h_states]
        a_base_flags = [s.target.avail_prob > 0.0 for s in a_states]
        h_base_pst, h_base_psb = solve_club_lineup(h_states, h_base_flags)
        a_base_pst, a_base_psb = solve_club_lineup(a_states, a_base_flags)

        # Also precompute a counterfactual "if fit" lineup for any ruled-out (avail==0) player
        # so their raw conditional distribution stays well-defined beside mult=0.0!
        # Wait: for avail_prob == 0.0, mult is 0.0, so mult * expected_points == 0.0 regardless;
        # emitting point-mass (1.0, 0.0, ...) for avail_prob == 0.0 is clean and instantaneous.

        grid_cdf: list[float] = []
        grid_pairs: list[tuple[int, int]] = []
        cum = 0.0
        max_g_grid = len(match_pred.joint_grid) - 1
        for gh in range(max_g_grid + 1):
            row = match_pred.joint_grid[gh]
            for ga in range(len(row)):
                pr = row[ga]
                if pr > 0.0:
                    cum += pr
                    grid_cdf.append(cum)
                    grid_pairs.append((gh, ga))
        if grid_cdf:
            grid_cdf[-1] = 1.0

        h_cbi_mult = max(0.72, min(1.40, match_pred.opp_pressure_home**p.dc_cbi_pressure_exp))
        a_cbi_mult = max(0.72, min(1.40, match_pred.opp_pressure_away**p.dc_cbi_pressure_exp))
        h_tkl_mult = max(0.85, min(1.20, match_pred.opp_pressure_home**p.dc_tkl_pressure_exp))
        a_tkl_mult = max(0.85, min(1.20, match_pred.opp_pressure_away**p.dc_tkl_pressure_exp))
        h_sv_mult = max(0.70, min(1.45, match_pred.opp_pressure_home**p.gk_saves_pressure_exp))
        a_sv_mult = max(0.70, min(1.45, match_pred.opp_pressure_away**p.gk_saves_pressure_exp))

        is_2627 = match_pred.season >= "2026-27"
        is_dc_era = match_pred.season >= "2025-26"
        cbi_bps_unit = 3 if is_2627 else 2
        dispossess_offset = 0.0 if is_2627 else -0.9

        pmf_counts = [[0] * (max_points + 1) for _ in range(n_tot)]
        avail_trials = [0] * n_tot
        sum_bon_cond = [0] * n_tot
        cnt_play_cond = [0] * n_tot
        cnt_ga0_cond = [0] * n_tot
        cnt_ga1_cond = [0] * n_tot
        if minute_evidence is not None:
            sub_appearances = [0] * n_tot
            sub_minutes = [0] * n_tot
            total_minutes = [0] * n_tot
            sixty_plus = [0] * n_tot

        def sample_club_minutes(
            offset: int,
            club_states: list[PreparedPlayerState],
            p_st: list[float],
            p_sb: list[float],
            mins_arr: list[int],
            entered_after: list[int] | None,
        ) -> list[int]:
            active: list[int] = []
            m = len(club_states)
            gk_local = [i for i in range(m) if club_states[i].target.position == "GK"]
            def_local = [i for i in range(m) if club_states[i].target.position == "DEF"]
            mid_local = [i for i in range(m) if club_states[i].target.position == "MID"]
            fwd_local = [i for i in range(m) if club_states[i].target.position == "FWD"]

            u_gk = rand()
            c_gk = 0.0
            for loc_i in gk_local:
                c_gk += p_st[loc_i]
                if u_gk < c_gk:
                    st = club_states[loc_i]
                    mins_arr[offset + loc_i] = 90 if rand() < st.p_60_if_start else 45
                    active.append(offset + loc_i)
                    break

            rng.shuffle(def_local)
            rng.shuffle(mid_local)
            rng.shuffle(fwd_local)
            u_sys = rand()
            c_prev = 0.0
            for loc_i in def_local + mid_local + fwd_local:
                st = club_states[loc_i]
                c_next = c_prev + p_st[loc_i]
                if math.floor(c_next - u_sys) > math.floor(c_prev - u_sys):
                    if rand() < st.p_60_if_start:
                        mins_arr[offset + loc_i] = (
                            90 if rand() < max(0.15, (st.mean_mins_if_start - 72.0) / 18.0) else 74
                        )
                    else:
                        mins_arr[offset + loc_i] = 52
                    active.append(offset + loc_i)
                elif p_sb[loc_i] > 0.0 and rand() < p_sb[loc_i]:
                    mins_arr[offset + loc_i] = max(
                        5, min(44, round(st.mean_mins_if_sub + gauss(0.0, 6.0)))
                    )
                    if entered_after is not None:
                        entered_after[offset + loc_i] = 90 - mins_arr[offset + loc_i]
                    if minute_evidence is not None:
                        sub_appearances[offset + loc_i] += 1
                        sub_minutes[offset + loc_i] += mins_arr[offset + loc_i]
                    active.append(offset + loc_i)
                c_prev = c_next
            return active

        def apply_lineup(
            offset: int,
            states: list[PreparedPlayerState],
            flags: list[bool],
            intervals: list[tuple[int, int, int]],
            mins_arr: list[int],
            entered_after: list[int],
        ) -> list[int]:
            _check_lineup(intervals, states, flags)
            active: list[int] = []
            for local, after, minutes in intervals:
                idx = offset + local
                mins_arr[idx] = minutes
                entered_after[idx] = after
                active.append(idx)
                if minute_evidence is not None and after:
                    sub_appearances[idx] += 1
                    sub_minutes[idx] += minutes
            return active

        def allocate_team_goals(
            g_scored: int,
            pen_share: float,
            active_idx: list[int],
            mins_arr: list[int],
            npg_arr: list[int],
            pg_arr: list[int],
            ast_arr: list[int],
            entered_after: list[int] | None,
            goal_credits: list[GoalCredit | None] | None,
        ) -> list[int]:
            goal_times: list[int] = []
            if g_scored <= 0 or (not active_idx and entered_after is None):
                return goal_times
            for _ in range(g_scored):
                goal_min = int(rand() * 90.0) + 1
                if entered_after is not None:
                    goal_times.append(goal_min)
                    on_pitch = [
                        idx
                        for idx in active_idx
                        if _on_pitch(entered_after[idx], mins_arr[idx], goal_min)
                    ]
                    if not on_pitch:
                        # The opposition still conceded. Never credit an absent player.
                        if goal_credits is not None:
                            goal_credits.append(None)
                        continue
                else:
                    on_pitch = [
                        idx
                        for idx in active_idx
                        if (
                            (mins_arr[idx] >= 52 and goal_min <= mins_arr[idx])
                            or (mins_arr[idx] < 52 and goal_min > (90 - mins_arr[idx]))
                        )
                    ]
                    if not on_pitch:
                        on_pitch = active_idx

                penalty = rand() < pen_share
                assister = None
                if penalty:
                    ranked_pen = sorted(
                        on_pitch, key=lambda idx: all_states[idx].pen_rank_score, reverse=True
                    )
                    scorer = (
                        ranked_pen[1]
                        if (len(ranked_pen) >= 2 and rand() > p.primary_pen_share)
                        else ranked_pen[0]
                    )
                    pg_arr[scorer] += 1
                    if len(on_pitch) > 1 and rand() < p.pen_assist_prob:
                        others = [j for j in on_pitch if j != scorer]
                        w_tot = sum(
                            0.65 * all_states[j].r_npg_90 + 0.35 * all_states[j].r_ast_90
                            for j in others
                        )
                        u_a = rand() * w_tot
                        ca = 0.0
                        for j in others:
                            ca += 0.65 * all_states[j].r_npg_90 + 0.35 * all_states[j].r_ast_90
                            if u_a <= ca:
                                ast_arr[j] += 1
                                assister = j
                                break
                else:
                    w_g_tot = sum(all_states[j].r_npg_90 for j in on_pitch)
                    u_g = rand() * w_g_tot
                    cg = 0.0
                    scorer = on_pitch[-1]
                    for j in on_pitch:
                        cg += all_states[j].r_npg_90
                        if u_g <= cg:
                            scorer = j
                            break
                    npg_arr[scorer] += 1

                    if len(on_pitch) > 1 and rand() < p.open_play_assist_prob:
                        others = [j for j in on_pitch if j != scorer]
                        w_a_tot = sum(all_states[j].r_ast_90 for j in others)
                        u_a = rand() * w_a_tot
                        ca = 0.0
                        for j in others:
                            ca += all_states[j].r_ast_90
                            if u_a <= ca:
                                ast_arr[j] += 1
                                assister = j
                                break
                if goal_credits is not None:
                    goal_credits.append(
                        GoalCredit(
                            goal_min,
                            penalty,
                            all_states[scorer].target.code,
                            all_states[assister].target.code if assister is not None else None,
                        )
                    )
            return goal_times

        # Research only. Each trial starts with an independent, reproducible seed.
        # Changed goal/event counts can no longer perturb the next trial's lineup.
        trial_seeds = random.Random(seed) if paired_trials else None
        for d_idx in range(draws):
            if trial_seeds is not None:
                trial_seed = trial_seeds.getrandbits(128)
                rng.seed(trial_seed)
            # 1. Sample availability flags for doubtful players
            if h_has_doubtful:
                h_flags = [
                    True
                    if s.target.avail_prob >= 1.0
                    else (
                        False
                        if s.target.avail_prob <= 0.0
                        else (
                            True
                            if (d_idx == draws - 1 and avail_trials[i] == 0)
                            else (rand() < s.target.avail_prob)
                        )
                    )
                    for i, s in enumerate(h_states)
                ]
                h_pst, h_psb = solve_club_lineup(h_states, h_flags)
            else:
                h_flags, h_pst, h_psb = h_base_flags, h_base_pst, h_base_psb

            if a_has_doubtful:
                a_flags = [
                    True
                    if s.target.avail_prob >= 1.0
                    else (
                        False
                        if s.target.avail_prob <= 0.0
                        else (
                            True
                            if (d_idx == draws - 1 and avail_trials[n_h + i] == 0)
                            else (rand() < s.target.avail_prob)
                        )
                    )
                    for i, s in enumerate(a_states)
                ]
                a_pst, a_psb = solve_club_lineup(a_states, a_flags)
            else:
                a_flags, a_pst, a_psb = a_base_flags, a_base_pst, a_base_psb

            trial_avail = h_flags + a_flags

            u_sc = rand()
            sc_idx = bisect.bisect_left(grid_cdf, u_sc)
            if sc_idx >= len(grid_pairs):
                sc_idx = len(grid_pairs) - 1
            gh, ga = grid_pairs[sc_idx]

            mins = [0] * n_tot
            npg = [0] * n_tot
            pg = [0] * n_tot
            ast = [0] * n_tot

            # Every starter enters at kickoff, including a keeper playing only 45.
            entry = [0] * n_tot if coherent_exposure else None
            if paired_lineups:
                # Independent per-side seeds keep the opposition's lineup unchanged
                # when a returning player alters selection or substitution counts.
                assert entry is not None
                h_draw = h_lineup.sample(h_flags, random.Random(trial_seed << 1))
                a_draw = a_lineup.sample(a_flags, random.Random((trial_seed << 1) | 1))
                act_h = apply_lineup(0, h_states, h_flags, h_draw, mins, entry)
                act_a = apply_lineup(n_h, a_states, a_flags, a_draw, mins, entry)
            else:
                act_h = sample_club_minutes(0, h_states, h_pst, h_psb, mins, entry)
                act_a = sample_club_minutes(n_h, a_states, a_pst, a_psb, mins, entry)

            goal_credits: list[GoalCredit | None] | None = (
                [] if attack_evidence is not None else None
            )
            home_times = allocate_team_goals(
                gh, match_pred.pen_share_home, act_h, mins, npg, pg, ast, entry, goal_credits
            )
            if goal_credits is not None and len(goal_credits) != gh:
                raise ValueError("home goal accounting mismatch")
            away_times = allocate_team_goals(
                ga, match_pred.pen_share_away, act_a, mins, npg, pg, ast, entry, goal_credits
            )
            if goal_credits is not None:
                if len(goal_credits) != gh + ga:
                    raise ValueError("away goal accounting mismatch")
                observed.append(AttackDraw(tuple(goal_credits[:gh]), tuple(goal_credits[gh:])))

            active_all = act_h + act_a
            bps_vals: list[int] = []
            trial_pts = [0] * len(active_all)

            for k_act, idx in enumerate(active_all):
                st = all_states[idx]
                pos = st.target.position
                m = mins[idx]
                is_home = idx < n_h
                opp_goals = ga if is_home else gh
                m90 = m / 90.0

                if entry is not None:
                    against = away_times if is_home else home_times
                    gc_on = sum(_on_pitch(entry[idx], m, minute) for minute in against)
                    if paired_trials and m < (90 if cameo_timing else 88):
                        # Keep cards/saves on the control stream when only the
                        # concession rule changed. A retimed 88/89-minute starter
                        # played 74 in the control. Never use these for exposure.
                        for _ in range(opp_goals):
                            rand()
                elif m >= 88 or opp_goals == 0:
                    gc_on = opp_goals
                else:
                    exp_gc = min(1.0, m90 * (1.25 if m < 45 else 0.98))
                    gc_on = sum(1 for _ in range(opp_goals) if rand() < exp_gc)

                cs_flag = 1 if (m >= 60 and gc_on == 0) else 0
                tot_g_i = npg[idx] + pg[idx]

                pts_i = (
                    (2 if m >= 60 else 1)
                    + tot_g_i * GOAL_PTS[pos]
                    + ast[idx] * 3
                    + (CS_PTS[pos] if cs_flag else 0)
                    - ((gc_on // 2) if pos in ("GK", "DEF") else 0)
                )

                pen_bps_each = 12 if is_dc_era else OPEN_GOAL_BPS[pos]
                bps_f = (
                    (6.0 if m >= 60 else 3.0)
                    + npg[idx] * OPEN_GOAL_BPS[pos]
                    + pg[idx] * pen_bps_each
                    + ast[idx] * 9.0
                    + (12.0 if (cs_flag and pos in ("GK", "DEF")) else 0.0)
                    - (4.0 * gc_on if pos in ("GK", "DEF") else 0.0)
                    + st.bps_base_90 * m90
                )

                if rand() < st.r_yc_90 * m90:
                    pts_i -= 1
                    bps_f -= 3.0

                if pos == "GK":
                    sv_mult = h_sv_mult if is_home else a_sv_mult
                    saves_i = _sample_gamma_int(rng, st.r_saves_90 * sv_mult * m90, 10.0)
                    pts_i += saves_i // 3
                    bps_f += (1.85 if is_2627 else 1.95) * saves_i
                else:
                    cbi_m = h_cbi_mult if is_home else a_cbi_mult
                    tkl_m = h_tkl_mult if is_home else a_tkl_mult
                    cbi_i = _sample_gamma_int(rng, st.r_cbi_90 * cbi_m * m90, p.dc_nb_r)
                    tkl_i = _sample_gamma_int(rng, st.r_tkl_90 * tkl_m * m90, p.dc_nb_r)
                    rec_i = _sample_gamma_int(rng, st.r_rec_90 * m90, p.dc_nb_r)

                    dc_val = (cbi_i + tkl_i) if pos == "DEF" else (cbi_i + tkl_i + rec_i)
                    thresh = 10 if pos == "DEF" else 12
                    if dc_val >= thresh and is_dc_era:
                        pts_i += 2

                    if is_dc_era:
                        bps_f += (
                            (cbi_i // cbi_bps_unit)
                            + 1.15 * tkl_i
                            + 1.75 * (rec_i // 3)
                            + dispossess_offset * m90
                        )
                    else:
                        bps_f += (cbi_i // 2) + 1.05 * tkl_i + 1.55 * (rec_i // 3) - 0.9 * m90

                bps_vals.append(round(bps_f + gauss(0.0, p.bps_sigma)))
                trial_pts[k_act] = pts_i

            active_map: dict[int, tuple[int, int, int]] = {}
            if bps_vals:
                ordered_bps = sorted(bps_vals)
                n_act = len(bps_vals)
                for k_act, idx in enumerate(active_all):
                    strictly_greater = n_act - bisect.bisect_right(ordered_bps, bps_vals[k_act])
                    bon = _BONUS_SLOTS[strictly_greater] if strictly_greater < 3 else 0
                    clamped = max(0, min(max_points, trial_pts[k_act] + bon))
                    ga_cnt = npg[idx] + pg[idx] + ast[idx]
                    active_map[idx] = (clamped, bon, ga_cnt)

            if scoring_observer is not None:
                assert entry is not None
                participants = tuple(
                    ScoredPlayer(
                        all_states[i].target.code,
                        all_states[i].target.team_code,
                        all_states[i].target.position,
                        entry[i],
                        mins[i],
                        trial_pts[k],
                        bps_vals[k],
                        *active_map[i],
                        target=all_states[i].target,
                        assist_rate=all_states[i].r_ast_90,
                    )
                    for k, i in enumerate(active_all)
                )
                scoring_observer(match_pred, d_idx, observed[-1], participants)

            for idx in range(n_tot):
                if not trial_avail[idx]:
                    continue
                avail_trials[idx] += 1
                res = active_map.get(idx)
                if res is None:
                    pmf_counts[idx][0] += 1
                    cnt_ga0_cond[idx] += 1
                else:
                    pts_fin, bon_fin, ga_fin = res
                    pmf_counts[idx][pts_fin] += 1
                    sum_bon_cond[idx] += bon_fin
                    cnt_play_cond[idx] += 1
                    if minute_evidence is not None:
                        total_minutes[idx] += mins[idx]
                        sixty_plus[idx] += int(mins[idx] >= 60)
                    if ga_fin == 0:
                        cnt_ga0_cond[idx] += 1
                    elif ga_fin == 1:
                        cnt_ga1_cond[idx] += 1

        out: dict[int, PlayerPredictionV3] = {}
        zero_pmf = (1.0, *(0.0 for _ in range(max_points)))
        for idx, st in enumerate(all_states):
            nt = avail_trials[idx]
            if nt <= 0:
                out[st.target.code] = PlayerPredictionV3(
                    code=st.target.code,
                    web_name=st.target.web_name,
                    position=st.target.position,
                    team_code=st.target.team_code,
                    expected_points=0.0,
                    expected_bonus=0.0,
                    distribution=zero_pmf,
                    ga_prob_zero=1.0,
                    ga_prob_one=0.0,
                    prob_appears_if_fit=0.0,
                )
            else:
                inv = 1.0 / nt
                dist_raw = [c * inv for c in pmf_counts[idx]]
                tot_m = math.fsum(dist_raw)
                dist = tuple(v / tot_m for v in dist_raw)
                exp_p = math.fsum(k * dist[k] for k in range(len(dist)))
                out[st.target.code] = PlayerPredictionV3(
                    code=st.target.code,
                    web_name=st.target.web_name,
                    position=st.target.position,
                    team_code=st.target.team_code,
                    expected_points=exp_p,
                    expected_bonus=sum_bon_cond[idx] * inv,
                    distribution=dist,
                    ga_prob_zero=min(1.0, cnt_ga0_cond[idx] * inv),
                    ga_prob_one=min(1.0, cnt_ga1_cond[idx] * inv),
                    prob_appears_if_fit=min(1.0, cnt_play_cond[idx] * inv),
                )
        if lineup_diagnostics is not None:
            for club, sampler in (
                (match_pred.home_code, h_lineup),
                (match_pred.away_code, a_lineup),
            ):
                lineup_diagnostics[club] = {
                    "fallback_draws": sampler.fallback_draws,
                    "relaxed_draws": sampler.relaxed_draws,
                    "flex_draws": sampler.flex_draws,
                    "cross_role_subs": sampler.cross_role_subs,
                }
                if cameo_timing:
                    lineup_diagnostics[club]["timed_subs"] = sampler.timed_subs
                    lineup_diagnostics[club]["short_subs"] = sampler.short_subs
                if single_forward:
                    lineup_diagnostics[club].update(
                        mixed_draws=sampler.mixed_draws,
                        switchable_draws=sampler.switchable_draws,
                        forced_start_draws=sampler.forced_start_draws,
                        forced_bench_draws=sampler.forced_bench_draws,
                        clipped_draws=sampler.clipped_draws,
                        restored_draws=sampler.restored_draws,
                        mixed_starts=sampler.mixed_starts,
                        pooled_start_sum=sampler.pooled_start_sum,
                        feasible_start_sum=sampler.feasible_start_sum,
                    )
                if forward_subs:
                    lineup_diagnostics[club]["forward_subs_used"] = sampler.forward_subs_used
                if forward_pool:
                    lineup_diagnostics[club]["pool_draws"] = sampler.pool_draws
        if minute_evidence is not None:
            for idx, st in enumerate(all_states):
                # Only the explicit substitution branch counts as a bench appearance.
                minute_evidence[st.target.code] = MinuteEvidence(
                    draws=draws,
                    available_trials=avail_trials[idx],
                    starts=cnt_play_cond[idx] - sub_appearances[idx],
                    sub_appearances=sub_appearances[idx],
                    sixty_plus=sixty_plus[idx],
                    total_minutes=total_minutes[idx],
                    starter_minutes=total_minutes[idx] - sub_minutes[idx],
                    sub_minutes=sub_minutes[idx],
                )
        if attack_evidence is not None:
            attack_evidence.extend(observed)
        return out
