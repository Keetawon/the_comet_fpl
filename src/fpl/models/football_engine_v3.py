"""Football Engine V3: Dynamic non-penalty xG + situational + Dixon-Coles NB engine."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

MAX_GOALS = 10
PENALTY_XG = 0.78


@dataclass(frozen=True, slots=True)
class HistoricalMatchSide:
    season: str
    season_idx: int
    gw: int
    fixture: int
    kickoff_ts: float
    team_code: int
    opponent_code: int
    was_home: bool
    goals: int
    goals_against: int
    team_xg: float | None
    pen_goals: int
    pen_attempts: int
    opp_pen_attempts: int
    red_cards: int
    opp_red_cards: int
    box_touches: int
    sot: int
    rest_hours: float | None
    opp_rest_hours: float | None
    missing_att: float
    missing_def: float
    opp_missing_att: float
    opp_missing_def: float
    is_promoted: bool
    opp_is_promoted: bool


@dataclass(frozen=True, slots=True)
class V3Hyperparameters:
    half_life_days: float = 75.0
    summer_retention: float = 0.55
    prior_matches: float = 5.5
    promoted_prior_matches: float = 4.5
    xg_blend_weight: float = 0.72
    box_sot_blend_weight: float = 0.12
    red_card_match_weight: float = 0.45
    pen_box_exponent: float = 0.65
    missing_att_coef: float = 0.30
    missing_def_coef: float = 0.22
    short_rest_penalty: float = 0.06
    nb_dispersion_r: float = 14.0
    dc_rho: float = -0.09


@dataclass(frozen=True, slots=True)
class MatchPredictionV3:
    season: str
    gw: int
    fixture: int
    home_code: int
    away_code: int
    lambda_home: float
    lambda_away: float
    home_pmf: tuple[float, ...]
    away_pmf: tuple[float, ...]
    cs_home: float
    cs_away: float
    p_home_win: float
    p_draw: float
    p_away_win: float
    most_likely_score: tuple[int, int]
    most_likely_score_prob: float
    joint_grid: tuple[tuple[float, ...], ...]
    pen_share_home: float = 0.08
    pen_share_away: float = 0.07
    opp_pressure_home: float = 1.0
    opp_pressure_away: float = 1.0


def negbin_pmf(mean: float, r: float, max_goals: int = MAX_GOALS) -> tuple[float, ...]:
    """Negative Binomial PMF with mean > 0 and dispersion r > 0 (r -> inf is Poisson)."""
    mu = max(0.03, float(mean))
    if r <= 0.0 or r > 500.0:
        probs = [math.exp(-mu) * (mu**k) / math.factorial(k) for k in range(max_goals)]
        tail = max(0.0, 1.0 - math.fsum(probs))
        probs.append(tail)
        tot = math.fsum(probs)
        return tuple(v / tot for v in probs)
    p = r / (r + mu)
    q = mu / (r + mu)
    probs = []
    log_p_r = r * math.log(p)
    for k in range(max_goals):
        log_prob = (
            math.lgamma(k + r) - math.lgamma(r) - math.lgamma(k + 1) + log_p_r + k * math.log(q)
        )
        probs.append(math.exp(log_prob))
    tail = max(0.0, 1.0 - math.fsum(probs))
    probs.append(tail)
    tot = math.fsum(probs)
    return tuple(v / tot for v in probs)


def dixon_coles_nb_grid(
    lambda_h: float, lambda_a: float, *, r: float, rho: float, max_goals: int = MAX_GOALS
) -> tuple[tuple[float, ...], ...]:
    """Construct normalized (max_goals+1)x(max_goals+1) Bivariate Dixon-Coles NB grid."""
    pmf_h = negbin_pmf(lambda_h, r, max_goals=max_goals)
    pmf_a = negbin_pmf(lambda_a, r, max_goals=max_goals)

    def tau(x: int, y: int) -> float:
        if x == 0 and y == 0:
            return max(0.05, 1.0 - lambda_h * lambda_a * rho)
        if x == 0 and y == 1:
            return max(0.05, 1.0 + lambda_h * rho)
        if x == 1 and y == 0:
            return max(0.05, 1.0 + lambda_a * rho)
        if x == 1 and y == 1:
            return max(0.05, 1.0 - rho)
        return 1.0

    raw_grid: list[list[float]] = []
    flat: list[float] = []
    for x in range(max_goals + 1):
        row: list[float] = []
        for y in range(max_goals + 1):
            val = pmf_h[x] * pmf_a[y] * tau(x, y)
            row.append(val)
            flat.append(val)
        raw_grid.append(row)

    total = math.fsum(flat)
    inv = 1.0 / total if total > 0.0 else 1.0
    return tuple(tuple(val * inv for val in row) for row in raw_grid)


def match_prediction_from_incumbent_pmfs(
    *,
    season: str,
    gw: int,
    fixture: int,
    home_code: int,
    away_code: int,
    home_pmf: Sequence[float],
    away_pmf: Sequence[float],
) -> MatchPredictionV3:
    """Build an independent scoreline grid from non-SDP incumbent marginal goal PMFs."""
    hp = tuple(float(v) for v in home_pmf)
    ap = tuple(float(v) for v in away_pmf)
    grid = tuple(tuple(hp[x] * ap[y] for y in range(len(ap))) for x in range(len(hp)))
    lam_h = math.fsum(i * p for i, p in enumerate(hp))
    lam_a = math.fsum(i * p for i, p in enumerate(ap))
    p_h = p_d = p_a = 0.0
    best_sc = (0, 0)
    best_pr = -1.0
    for x in range(len(hp)):
        for y in range(len(ap)):
            pr = grid[x][y]
            if pr > best_pr and x < MAX_GOALS and y < MAX_GOALS:
                best_pr = pr
                best_sc = (x, y)
            if x > y:
                p_h += pr
            elif x == y:
                p_d += pr
            else:
                p_a += pr
    return MatchPredictionV3(
        season=season,
        gw=gw,
        fixture=fixture,
        home_code=home_code,
        away_code=away_code,
        lambda_home=lam_h,
        lambda_away=lam_a,
        home_pmf=hp,
        away_pmf=ap,
        cs_home=ap[0],
        cs_away=hp[0],
        p_home_win=p_h,
        p_draw=p_d,
        p_away_win=p_a,
        most_likely_score=best_sc,
        most_likely_score_prob=best_pr,
        joint_grid=grid,
        pen_share_home=0.08,
        pen_share_away=0.07,
        opp_pressure_home=max(0.6, min(1.5, lam_a / 1.25)),
        opp_pressure_away=max(0.6, min(1.5, lam_h / 1.45)),
    )


def _solve_ipf(
    obs: list[tuple[int, int, bool, float, float]],
    *,
    prior_att: dict[int, float],
    prior_def: dict[int, float],
    prior_weight_by_team: dict[int, float],
    sweeps: int = 35,
) -> tuple[float, float, dict[int, float], dict[int, float]]:
    """Opponent-adjusted weighted multiplicative rating solver: rate = venue * att[i] * def[j]."""
    if not obs:
        return 1.45, 1.15, dict(prior_att), dict(prior_def)

    home_num = home_den = away_num = away_den = 0.0
    teams: set[int] = set()
    for i, j, is_home, y, w in obs:
        teams.add(i)
        teams.add(j)
        if is_home:
            home_num += w * y
            home_den += w
        else:
            away_num += w * y
            away_den += w

    mu_h = home_num / home_den if home_den > 0.0 else 1.45
    mu_a = away_num / away_den if away_den > 0.0 else 1.15
    att = {t: prior_att.get(t, 1.0) for t in teams}
    dfn = {t: prior_def.get(t, 1.0) for t in teams}
    ordered_teams = sorted(teams)

    for _ in range(sweeps):
        num_a = {t: prior_weight_by_team.get(t, 5.0) * prior_att.get(t, 1.0) for t in ordered_teams}
        den_a = {t: prior_weight_by_team.get(t, 5.0) for t in ordered_teams}
        for i, j, is_home, y, w in obs:
            venue = mu_h if is_home else mu_a
            num_a[i] += w * y
            den_a[i] += w * venue * dfn[j]
        for t in ordered_teams:
            att[t] = max(0.30, min(2.60, num_a[t] / max(1e-6, den_a[t])))

        g_att = math.exp(math.fsum(math.log(att[t]) for t in ordered_teams) / len(ordered_teams))
        for t in ordered_teams:
            att[t] /= g_att

        num_d = {t: prior_weight_by_team.get(t, 5.0) * prior_def.get(t, 1.0) for t in ordered_teams}
        den_d = {t: prior_weight_by_team.get(t, 5.0) for t in ordered_teams}
        for i, j, is_home, y, w in obs:
            venue = mu_h if is_home else mu_a
            num_d[j] += w * y
            den_d[j] += w * venue * att[i]
        for t in ordered_teams:
            dfn[t] = max(0.35, min(2.40, num_d[t] / max(1e-6, den_d[t])))

        g_def = math.exp(math.fsum(math.log(dfn[t]) for t in ordered_teams) / len(ordered_teams))
        for t in ordered_teams:
            dfn[t] /= g_def

        h_den_adj = a_den_adj = 0.0
        for i, j, is_home, _, w in obs:
            if is_home:
                h_den_adj += w * att[i] * dfn[j]
            else:
                a_den_adj += w * att[i] * dfn[j]
        if h_den_adj > 0.0:
            mu_h = home_num / h_den_adj
        if a_den_adj > 0.0:
            mu_a = away_num / a_den_adj

    return mu_h, mu_a, att, dfn


_DEFAULT_FB_V3_PARAMS = V3Hyperparameters()


class FootballEngineV3:
    """Point-in-time Football Engine V3."""

    def __init__(self, params: V3Hyperparameters = _DEFAULT_FB_V3_PARAMS) -> None:
        self.params = params
        self._mu_np_h = 1.35
        self._mu_np_a = 1.10
        self._att_np: dict[int, float] = {}
        self._def_np: dict[int, float] = {}
        self._att_box: dict[int, float] = {}
        self._def_box: dict[int, float] = {}
        self._base_pen_rate_h = 0.10
        self._base_pen_rate_a = 0.08
        self._prom_att_prior = 0.74
        self._prom_def_prior = 1.28
        self._known_teams: frozenset[int] = frozenset()

    @property
    def known_team_codes(self) -> frozenset[int]:
        return self._known_teams

    def fit(
        self,
        history: Sequence[HistoricalMatchSide],
        *,
        target_season_idx: int,
        cutoff_ts: float,
        promoted_codes_in_target: frozenset[int],
    ) -> None:
        p = self.params
        usable = [r for r in history if r.kickoff_ts < cutoff_ts]
        if not usable:
            return

        prior_prom = [r for r in usable if r.season_idx < target_season_idx and r.is_promoted]
        prior_all = [r for r in usable if r.season_idx < target_season_idx]
        if len(prior_prom) >= 40 and prior_all:
            mean_g_all = math.fsum(r.goals for r in prior_all) / len(prior_all)
            mean_g_prom = math.fsum(r.goals for r in prior_prom) / len(prior_prom)
            mean_ga_prom = math.fsum(r.goals_against for r in prior_prom) / len(prior_prom)
            if mean_g_all > 0.0:
                self._prom_att_prior = max(0.55, min(0.95, mean_g_prom / mean_g_all))
                self._prom_def_prior = max(1.05, min(1.55, mean_ga_prom / mean_g_all))

        xg_rows = [r for r in usable if r.team_xg is not None]
        if xg_rows:
            sum_npg = math.fsum(max(0.0, r.goals - r.pen_goals) for r in xg_rows)
            sum_npxg = math.fsum(
                max(0.0, (r.team_xg or 0.0) - PENALTY_XG * r.pen_attempts) for r in xg_rows
            )
            npxg_scale = sum_npg / sum_npxg if sum_npxg > 0.0 else 1.0
        else:
            npxg_scale = 1.0

        tot_npg_all = math.fsum(max(0.0, r.goals - r.pen_goals) for r in usable)
        tot_pressure_all = math.fsum(0.035 * r.box_touches + 0.16 * r.sot for r in usable)
        pressure_scale = tot_npg_all / tot_pressure_all if tot_pressure_all > 0.0 else 1.0

        ln2 = math.log(2.0)
        np_obs: list[tuple[int, int, bool, float, float]] = []
        box_obs: list[tuple[int, int, bool, float, float]] = []
        pen_h_num = pen_h_den = pen_a_num = pen_a_den = 0.0

        all_teams: set[int] = set(promoted_codes_in_target)
        seen_teams: set[int] = set()

        for r in usable:
            all_teams.add(r.team_code)
            all_teams.add(r.opponent_code)
            seen_teams.add(r.team_code)

            age_days = max(0.0, (cutoff_ts - r.kickoff_ts) / 86_400.0)
            seasons_ago = max(0, target_season_idx - r.season_idx)
            w_time = math.exp(-ln2 * age_days / p.half_life_days) * (
                p.summer_retention**seasons_ago
            )
            if w_time < 1e-4:
                continue
            w_rc = p.red_card_match_weight if (r.red_cards > 0 or r.opp_red_cards > 0) else 1.0
            w = w_time * w_rc

            npg = max(0.0, float(r.goals - r.pen_goals))
            pressure_proxy = (0.035 * r.box_touches + 0.16 * r.sot) * pressure_scale
            if r.team_xg is not None:
                npxg = max(0.0, r.team_xg - PENALTY_XG * r.pen_attempts) * npxg_scale
                w_np_g = max(0.0, 1.0 - p.xg_blend_weight - p.box_sot_blend_weight)
                y_np = (
                    p.xg_blend_weight * npxg
                    + p.box_sot_blend_weight * pressure_proxy
                    + w_np_g * npg
                )
            else:
                y_np = 0.55 * pressure_proxy + 0.45 * npg

            np_obs.append((r.team_code, r.opponent_code, r.was_home, y_np, w))
            box_obs.append(
                (r.team_code, r.opponent_code, r.was_home, max(1.0, float(r.box_touches)), w)
            )

            if r.was_home:
                pen_h_num += w_time * (PENALTY_XG * r.pen_attempts)
                pen_h_den += w_time
            else:
                pen_a_num += w_time * (PENALTY_XG * r.pen_attempts)
                pen_a_den += w_time

        self._known_teams = frozenset(seen_teams | promoted_codes_in_target)
        prior_att = {
            t: (self._prom_att_prior if t in promoted_codes_in_target else 1.0) for t in all_teams
        }
        prior_def = {
            t: (self._prom_def_prior if t in promoted_codes_in_target else 1.0) for t in all_teams
        }
        prior_w = {
            t: (p.promoted_prior_matches if t in promoted_codes_in_target else p.prior_matches)
            for t in all_teams
        }

        self._mu_np_h, self._mu_np_a, self._att_np, self._def_np = _solve_ipf(
            np_obs, prior_att=prior_att, prior_def=prior_def, prior_weight_by_team=prior_w
        )
        _, _, self._att_box, self._def_box = _solve_ipf(
            box_obs,
            prior_att={t: (0.80 if t in promoted_codes_in_target else 1.0) for t in all_teams},
            prior_def={t: (1.18 if t in promoted_codes_in_target else 1.0) for t in all_teams},
            prior_weight_by_team=prior_w,
            sweeps=25,
        )
        self._base_pen_rate_h = pen_h_num / pen_h_den if pen_h_den > 0.0 else 0.10
        self._base_pen_rate_a = pen_a_num / pen_a_den if pen_a_den > 0.0 else 0.08

    def _rest_factor(self, own_rest: float | None, opp_rest: float | None, was_home: bool) -> float:
        if own_rest is None or opp_rest is None:
            return 1.0
        p = self.params
        if p.short_rest_penalty == 0.0:
            return 1.0
        own_tired = 1.0 if own_rest < 84.0 else (0.4 if own_rest < 102.0 else 0.0)
        opp_tired = 1.0 if opp_rest < 84.0 else (0.4 if opp_rest < 102.0 else 0.0)
        away_amp = 1.25 if not was_home else 0.85
        delta = (
            -p.short_rest_penalty * away_amp * own_tired + 0.65 * p.short_rest_penalty * opp_tired
        )
        return math.exp(delta)

    def predict_fixture(
        self,
        *,
        season: str,
        gw: int,
        fixture: int,
        home_code: int,
        away_code: int,
        home_promoted: bool = False,
        away_promoted: bool = False,
        home_rest_hours: float | None = None,
        away_rest_hours: float | None = None,
        home_missing_att: float = 0.0,
        home_missing_def: float = 0.0,
        away_missing_att: float = 0.0,
        away_missing_def: float = 0.0,
        pressure_ratios: tuple[float, float] | None = None,
    ) -> MatchPredictionV3:
        p = self.params
        h_att = self._att_np.get(home_code, self._prom_att_prior if home_promoted else 1.0)
        h_def = self._def_np.get(home_code, self._prom_def_prior if home_promoted else 1.0)
        a_att = self._att_np.get(away_code, self._prom_att_prior if away_promoted else 1.0)
        a_def = self._def_np.get(away_code, self._prom_def_prior if away_promoted else 1.0)

        lam_np_h = self._mu_np_h * h_att * a_def
        lam_np_a = self._mu_np_a * a_att * h_def

        h_box = self._att_box.get(home_code, 0.80 if home_promoted else 1.0) * self._def_box.get(
            away_code, 1.18 if away_promoted else 1.0
        )
        a_box = self._att_box.get(away_code, 0.80 if away_promoted else 1.0) * self._def_box.get(
            home_code, 1.18 if home_promoted else 1.0
        )
        lam_pen_h = self._base_pen_rate_h * (max(0.3, h_box) ** p.pen_box_exponent)
        lam_pen_a = self._base_pen_rate_a * (max(0.3, a_box) ** p.pen_box_exponent)

        # V3.1 research only. Do not multiply penalties or player scoring shares.
        if pressure_ratios is not None:
            h_ratio, a_ratio = pressure_ratios
            if not all(math.isfinite(v) and v > 0 for v in pressure_ratios):
                raise ValueError("invalid fixture pressure ratios")
            lam_np_h *= h_ratio**p.box_sot_blend_weight
            lam_np_a *= a_ratio**p.box_sot_blend_weight
            h_box *= h_ratio
            a_box *= a_ratio

        sit_h = math.exp(
            -p.missing_att_coef * home_missing_att + p.missing_def_coef * away_missing_def
        ) * self._rest_factor(home_rest_hours, away_rest_hours, True)
        sit_a = math.exp(
            -p.missing_att_coef * away_missing_att + p.missing_def_coef * home_missing_def
        ) * self._rest_factor(away_rest_hours, home_rest_hours, False)

        lam_h = max(0.15, (lam_np_h + lam_pen_h) * sit_h)
        lam_a = max(0.12, (lam_np_a + lam_pen_a) * sit_a)
        pen_share_h = lam_pen_h / max(1e-6, lam_np_h + lam_pen_h)
        pen_share_a = lam_pen_a / max(1e-6, lam_np_a + lam_pen_a)

        grid = dixon_coles_nb_grid(
            lam_h, lam_a, r=p.nb_dispersion_r, rho=p.dc_rho, max_goals=MAX_GOALS
        )
        home_pmf = tuple(
            math.fsum(grid[x][y] for y in range(MAX_GOALS + 1)) for x in range(MAX_GOALS + 1)
        )
        away_pmf = tuple(
            math.fsum(grid[x][y] for x in range(MAX_GOALS + 1)) for y in range(MAX_GOALS + 1)
        )

        # Normalize marginals to exact 1.0 within floating-point precision
        sh = math.fsum(home_pmf)
        sa = math.fsum(away_pmf)
        home_pmf = tuple(v / sh for v in home_pmf)
        away_pmf = tuple(v / sa for v in away_pmf)

        cs_home = away_pmf[0]
        cs_away = home_pmf[0]

        p_h = p_d = p_a = 0.0
        best_score = (0, 0)
        best_prob = -1.0
        for x in range(MAX_GOALS + 1):
            for y in range(MAX_GOALS + 1):
                pr = grid[x][y]
                if pr > best_prob and x < MAX_GOALS and y < MAX_GOALS:
                    best_prob = pr
                    best_score = (x, y)
                if x > y:
                    p_h += pr
                elif x == y:
                    p_d += pr
                else:
                    p_a += pr

        mean_h = math.fsum(x * home_pmf[x] for x in range(MAX_GOALS + 1))
        mean_a = math.fsum(y * away_pmf[y] for y in range(MAX_GOALS + 1))

        return MatchPredictionV3(
            season=season,
            gw=gw,
            fixture=fixture,
            home_code=home_code,
            away_code=away_code,
            lambda_home=mean_h,
            lambda_away=mean_a,
            home_pmf=home_pmf,
            away_pmf=away_pmf,
            cs_home=cs_home,
            cs_away=cs_away,
            p_home_win=p_h,
            p_draw=p_d,
            p_away_win=p_a,
            most_likely_score=best_score,
            most_likely_score_prob=best_prob,
            joint_grid=grid,
            pen_share_home=pen_share_h,
            pen_share_away=pen_share_a,
            opp_pressure_home=a_box,
            opp_pressure_away=h_box,
        )
