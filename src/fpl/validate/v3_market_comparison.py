"""Comet V3.1 offline regulation-time price comparisons. No outcomes or fitting."""

import hashlib
import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal, Self, get_args

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PositiveInt,
    TypeAdapter,
    model_validator,
)

from fpl.artifacts.prospective_points import (
    ForecastTeamFixtureRow,
    ProspectivePointsArtifact,
)
from fpl.artifacts.v3_score_evidence import ScoreEvidence, read_score_evidence
from fpl.validate.v3_evidence_input import read_evidence_forecast, unique_fields, utc_instant

Market = Literal["home_clean_sheet", "away_clean_sheet", "both_score", "over_2_5", "result"]
type Pair = tuple[ForecastTeamFixtureRow, ForecastTeamFixtureRow]
type BookKey = tuple[str, int, Market]
type Probabilities = dict[str, float]


class Quote(BaseModel):
    """A single complete contemporaneous provider set of decimal odds."""

    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)
    provider: str = Field(pattern=r"^\S(?:.*\S)?$")
    season: str = Field(pattern=r"^\d{4}-\d{2}$")
    gw: PositiveInt
    fixture: PositiveInt
    home_code: PositiveInt
    away_code: PositiveInt
    observed_at: Annotated[datetime, BeforeValidator(utc_instant)]
    market: Market
    prices: dict[str, Annotated[float, Field(gt=1)]]

    @model_validator(mode="after")
    def complete(self) -> Self:
        expected = {"home", "draw", "away"} if self.market == "result" else {"yes", "no"}
        if self.prices.keys() != expected:
            raise ValueError(f"{self.market} requires exactly {sorted(expected)}")
        return self


def _fixtures(artifact: ProspectivePointsArtifact) -> dict[int, Pair]:
    grouped: dict[int, list[ForecastTeamFixtureRow]] = defaultdict(list)
    code_by_id: dict[int, int] = {}
    id_by_code: dict[int, int] = {}
    for row in artifact.team_fixture_rows:
        if row.team_code is not None and (
            code_by_id.setdefault(row.team_id, row.team_code) != row.team_code
            or id_by_code.setdefault(row.team_code, row.team_id) != row.team_id
        ):
            raise ValueError(f"conflicting team identity in fixture {row.fixture}")
        grouped[row.fixture].append(row)
    if len(grouped) != artifact.manifest.fixture_count:
        raise ValueError("forecast needs team rows for every fixture")
    fixtures = {}
    for fixture, sides in grouped.items():
        home, away = sorted(sides, key=lambda row: not row.was_home)
        if not (
            home.was_home
            and not away.was_home
            and home.gw == away.gw
            and home.team_id == away.opponent_team_id
            and away.team_id == home.opponent_team_id
            and home.kickoff_time == away.kickoff_time
            and home.kickoff_time.utcoffset() == away.kickoff_time.utcoffset() == timedelta(0)
        ):
            raise ValueError(
                f"fixture {fixture} needs reciprocal home/away identity and UTC kickoff"
            )
        for team, opponent in ((home, away), (away, home)):
            if abs(team.probability_clean_sheet - opponent.goals_for_distribution[0]) > 1e-9:
                raise ValueError(f"fixture {fixture} inconsistent clean sheet")
        fixtures[fixture] = (home, away)
    return fixtures


def _latest(
    quotes: list[Quote], fixtures: dict[int, Pair], cutoff: datetime
) -> tuple[dict[BookKey, Quote], Counter[str]]:
    chosen: dict[BookKey, Quote] = {}
    seen = set()
    excluded: Counter[str] = Counter()
    for quote in quotes:
        pair = fixtures.get(quote.fixture)
        if pair is None or (quote.season, quote.gw, quote.home_code, quote.away_code) != (
            pair[0].season,
            pair[0].gw,
            pair[0].team_code,
            pair[1].team_code,
        ):
            excluded["identity_mismatch"] += 1
            continue
        if quote.observed_at >= pair[0].kickoff_time:
            excluded["in_play"] += 1
            continue
        if quote.observed_at > cutoff:
            excluded["after_cutoff"] += 1
            continue
        key = (quote.provider, quote.fixture, quote.market)
        stamp = (key, quote.observed_at)
        if stamp in seen:
            raise ValueError(f"duplicate eligible quote time {stamp}")
        seen.add(stamp)
        if key in chosen:
            excluded["superseded"] += 1
            if chosen[key].observed_at > quote.observed_at:
                continue
        chosen[key] = quote
    return chosen, excluded


def _comet(market: Market, pair: Pair, score: ScoreEvidence | None) -> Probabilities | None:
    if market == "home_clean_sheet":
        yes = pair[0].probability_clean_sheet
    elif market == "away_clean_sheet":
        yes = pair[1].probability_clean_sheet
    elif score is None:
        return None
    elif market == "result":
        return {"home": score.p_home_win, "draw": score.p_draw, "away": score.p_away_win}
    else:
        yes = math.fsum(
            p
            for i, row in enumerate(score.joint_grid)
            for j, p in enumerate(row)
            if (i > 0 and j > 0 if market == "both_score" else i + j >= 3)
        )
    return {"yes": yes, "no": 1 - yes}


def _comparison(quote: Quote | None, comet: Probabilities | None) -> dict[str, Any]:
    implied = gap = None
    overround = None
    if quote:
        inverse = {side: 1 / price for side, price in quote.prices.items()}
        total = math.fsum(inverse.values())
        implied = {side: p / total for side, p in inverse.items()}
        overround = total - 1
        if comet:
            gap = {side: 100 * (p - implied[side]) for side, p in comet.items()}
    return {
        "observed_at": quote.observed_at.isoformat() if quote else None,
        "prices": quote.prices if quote else None,
        "overround": overround,
        "implied": implied,
        "comet": comet,
        "gap_pp": gap,
    }


def compare_markets(
    forecast: bytes, quotes: bytes, *, deadline: str, recorded_at: str
) -> dict[str, Any]:
    """Compare only evidence known at all three cutoffs, keeping each book separate."""
    artifact = read_evidence_forecast(forecast)
    manifest = artifact.manifest
    role = manifest.component_modes.get("forecast_role")
    if role != "primary":
        raise ValueError("forecast_role must be primary")
    official = utc_instant(deadline)
    recorded = utc_instant(recorded_at)
    as_of = manifest.as_of
    bootstrap = manifest.live_inputs.bootstrap_known_at
    if as_of.utcoffset() != timedelta(0) or bootstrap.utcoffset() != timedelta(0):
        raise ValueError("forecast timestamps must be UTC")
    if max(as_of, recorded) > official:
        raise ValueError("forecast cutoff and recording must be by deadline")
    cutoff = min(as_of, recorded, official)
    if bootstrap > cutoff:
        raise ValueError("bootstrap known after comparison cutoff")
    fixtures = _fixtures(artifact)
    scores = read_score_evidence(artifact)
    sets = TypeAdapter(list[Quote]).validate_python(
        json.loads(quotes, object_pairs_hook=unique_fields)
    )
    chosen, excluded = _latest(sets, fixtures, cutoff)
    providers: list[str | None] = [*sorted({q.provider for q in sets})]
    rows = []
    coverage: Counter[str] = Counter()
    for fixture, pair in sorted(fixtures.items()):
        home, away = pair
        score = scores.get(fixture)
        for market in get_args(Market):
            comet = _comet(market, pair, score)
            for provider in providers or [None]:
                quote = chosen.get((provider, fixture, market)) if provider else None
                if home.team_code is None or away.team_code is None:
                    status = "missing_team_code"
                elif max(recorded, as_of) >= home.kickoff_time:
                    status = "forecast_at_or_after_kickoff"
                elif quote is None:
                    status = "missing_quote"
                elif comet is None:
                    status = "missing_score_evidence"
                else:
                    status = "compared"
                coverage[status] += 1
                rows.append(
                    dict(
                        provider=provider,
                        fixture=fixture,
                        gw=home.gw,
                        lead=home.gw - manifest.gw_from + 1,
                        home_code=home.team_code,
                        away_code=away.team_code,
                        kickoff_time=home.kickoff_time.isoformat(),
                        market=market,
                        status=status,
                        engine=score.engine if score else "unknown",
                        **_comparison(quote, comet if status == "compared" else None),
                    )
                )
    return {
        "version": "3.1",
        "scope": "regulation_time_price_comparison_only",
        "forecast_sha256": hashlib.sha256(forecast).hexdigest(),
        "season": manifest.season,
        "forecast_role": role,
        "origin_gw": manifest.gw_from,
        "gw_to": manifest.gw_to,
        "as_of": as_of.isoformat(),
        "recorded_at": recorded.isoformat(),
        "deadline": official.isoformat(),
        "quote_cutoff": cutoff.isoformat(),
        "bootstrap_known_at": bootstrap.isoformat(),
        "review": ["legacy_cutoff_after_recording"] if recorded < as_of else [],
        "tail_semantics": "Both axes end at 10+ goals. The engine counts (10+, 10+) as a draw.",
        "fixture_count": len(fixtures),
        "quote_count": len(sets),
        "selected_count": len(chosen),
        "coverage": dict(coverage),
        "excluded": dict(excluded),
        "rows": rows,
    }
