"""Publish verified, original player-week evidence in an opt-in dashboard copy."""

import json
import math
import shutil
import tempfile
from collections import defaultdict
from collections.abc import Mapping
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

import polars as pl
from pydantic import BaseModel, ConfigDict, Field, NonNegativeInt, PositiveInt

from fpl.artifacts.prospective_points import ProspectivePointsArtifact
from fpl.availability import DATED_SUSPENSION_RULE, cleared
from fpl.publish import dashboard_json
from fpl.publish.export import _canonical_json_bytes, _sha256_bytes
from fpl.publish.v31_player_history import load_player_history_evidence
from fpl.storage.ledger import derive_run_id
from fpl.validate.v3_evidence_input import (
    is_primary_v3,
    read_evidence_forecast,
    unique_fields,
    utc_instant,
)
from fpl.validate.v3_fixture_availability import _original_multiplier, audit_availability

type Data = dict[str, Any]
type Documents = Mapping[str, Mapping[str, Any]]


class _Record(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)


class _Recent(_Record):
    games: PositiveInt = Field(le=5)
    minutes_games: NonNegativeInt
    starts_games: NonNegativeInt
    minutes: NonNegativeInt | None
    starts: NonNegativeInt | None
    sixty: NonNegativeInt | None

    def check(self) -> None:
        if (
            max(self.minutes_games, self.starts_games) > self.games
            or (self.starts is None) != (self.starts_games == 0)
            or (self.minutes is None) != (self.minutes_games == 0)
            or (self.sixty is None) != (self.minutes_games == 0)
            or (self.starts is not None and self.starts > self.starts_games)
        ):
            raise ValueError("invalid recent measurements")
        if self.minutes is not None and self.sixty is not None:
            maximum = 90 * self.sixty + 59 * (self.minutes_games - self.sixty)
            if self.sixty > self.minutes_games or not 60 * self.sixty <= self.minutes <= maximum:
                raise ValueError("inconsistent measured minutes")


class _Leg(_Record):
    fixture: PositiveInt
    date_relation: Literal["before", "on", "after", "unknown"]


class _Week(_Record):
    gw: PositiveInt
    schedule: Literal["scheduled", "blank", "missing"]
    raw_xp: float = Field(ge=0)
    adjusted_xp: float = Field(ge=0)
    if_available_xp: float | None
    input_role: Literal["next_round", "carried_forward"]
    legs: list[_Leg]


class _Decision(_Record):
    schema_version: int = Field(ge=1, le=1)
    player_model: Literal["comet_v3_full_engine"]
    forecast_role: Literal["primary"]
    recorded_at: str
    bootstrap_known_at: str
    next_gw: PositiveInt
    notice_kind: Literal["injury", "suspension", "parent_club"] | None
    notice_date: str | None
    recent: _Recent | None
    weeks: list[_Week]


def _match(row: Mapping[str, Any], **expected: Any) -> None:
    for key, value in expected.items():
        actual = row[key]
        if actual != value or isinstance(actual, bool) != isinstance(value, bool):
            raise ValueError(f"decision evidence disagrees on {key}")


def _one(rows: list[Data], run_id: str) -> Data:
    matches = [row for row in rows if row["run_id"] == run_id]
    if len(matches) != 1:
        raise ValueError("expected exactly one registered forecast")
    return matches[0]


def _calendar(documents: Documents, run: Data) -> dict[int, dict[int, Data]]:
    calendar: dict[int, dict[int, Data]] = {}
    for team in documents["fixture_matrix.json"]["teams"]:
        if team["run_id"] != run["run_id"]:
            continue
        _match(team, season=run["season"])
        club = team["team_code"]
        if (
            type(club) is not int
            or club in calendar
            or utc_instant(team["as_of"]) != utc_instant(run["as_of"])
        ):
            raise ValueError("duplicate or stale club")
        calendar[club] = {}
        for leg in team["fixtures"]:
            fixture = leg["fixture"]
            if (
                type(fixture) is not int
                or type(leg["gw"]) is not int
                or fixture in calendar[club]
                or not run["gw_from"] <= leg["gw"] <= run["gw_to"]
            ):
                raise ValueError("duplicate or out-of-range team fixture")
            calendar[club][fixture] = leg
    return calendar


def _validate_weeks(
    player: Data, d: _Decision, run: Data, calendar: dict[int, Data], *, dated: bool
) -> None:
    status = player["availability_status"]
    chance = player["chance_of_playing"]
    first = player["availability_multiplier"]
    if (
        not isinstance(status, str)
        or (chance is not None and (type(chance) not in (int, float) or not 0 <= chance <= 100))
        or type(first) not in (int, float)
    ):
        raise ValueError("invalid original availability")
    notice = date.fromisoformat(d.notice_date) if d.notice_date else None
    year = int(run["season"][:4])
    if (
        (notice is not None and not date(year, 7, 1) <= notice < date(year + 1, 7, 1))
        or (d.notice_kind is None) != (notice is None)
        or d.notice_date != (notice.isoformat() if notice else None)
        or (
            notice
            and d.notice_kind
            != {"i": "injury", "d": "injury", "s": "suspension", "n": "parent_club"}.get(status)
        )
    ):
        raise ValueError("invalid original notice")
    if [w.gw for w in d.weeks] != list(range(run["gw_from"], run["gw_to"] + 1)):
        raise ValueError("incomplete decision horizon")
    chips = {c["fixture"]: c for c in player["fixtures"]}
    if len(chips) != len(player["fixtures"]) or any(type(i) is not int for i in chips):
        raise ValueError("duplicate player fixture")
    for week in d.weeks:
        expected = {i for i, f in calendar.items() if f["gw"] == week.gw}
        ids = {leg.fixture for leg in week.legs}
        schedule = "missing" if ids != expected else "scheduled" if ids else "blank"
        multiplier = _original_multiplier(status, chance)
        if dated and notice and status in {"s", "n"} and chance == 0:
            if any(
                cleared(utc_instant(calendar[i]["kickoff_time"]), notice) for i in ids & expected
            ):
                multiplier = 1.0
        if week.gw == d.next_gw and first != multiplier:
            raise ValueError("invalid original availability")
        if (
            not ids <= expected
            or len(ids) != len(week.legs)
            or week.schedule != schedule
            or week.input_role != ("next_round" if week.gw == d.next_gw else "carried_forward")
            or week.if_available_xp
            != (week.raw_xp if multiplier and schedule != "missing" else None)
            or not math.isclose(
                week.adjusted_xp, week.raw_xp * multiplier, abs_tol=1e-10, rel_tol=0
            )
        ):
            raise ValueError("inconsistent decision week")
        total = 0.0
        for leg in week.legs:
            chip = chips.pop(leg.fixture)
            team = calendar[leg.fixture]
            _match(
                chip,
                gw=week.gw,
                opponent_team_code=team["opponent_team_code"],
                was_home=team["was_home"],
                kickoff_time=team["kickoff_time"],
            )
            day = utc_instant(chip["kickoff_time"]).astimezone(ZoneInfo("Europe/London")).date()
            relation = (
                "unknown"
                if not notice
                else "before"
                if day < notice
                else "on"
                if day == notice
                else "after"
            )
            xp = chip["expected_points"]
            if leg.date_relation != relation or type(xp) not in (float, int) or xp < 0:
                raise ValueError("invalid player fixture decision")
            total += xp
        if not math.isclose(total, week.raw_xp, rel_tol=0, abs_tol=1e-9) or (
            not ids and (week.raw_xp != 0 or week.adjusted_xp != 0)
        ):
            raise ValueError("decision xP disagrees with player legs")
    if chips:
        raise ValueError("orphan player fixture")


def validate_decisions(documents: Documents, manifest: Data) -> None:
    """Validate only enriched runs. Legacy runs retain their existing contract."""
    players = documents["players.json"]["players"]
    for run_id in {p["run_id"] for p in players if "decision" in p}:
        run = _one(manifest["runs"], run_id)
        calendar = _calendar(documents, run)
        modes = _one(documents["player_forecast_vs_actual.json"]["runs"], run_id)["component_modes"]
        rule = modes.get("availability.rule")
        if rule not in {None, DATED_SUSPENSION_RULE}:
            raise ValueError("unknown availability rule")
        cutoff = utc_instant(run["as_of"])
        exported = utc_instant(manifest["source"]["export_created_at"])
        generated = utc_instant(manifest["generated_at"])
        club_games: dict[int, int | None] = {}
        stamps: set[tuple[datetime, datetime]] = set()
        horizons = {
            row["code"]: row["horizons"]
            for row in documents["player_horizons.json"]["players"]
            if row["run_id"] == run_id
        }
        for player in players:
            if player["run_id"] != run_id:
                continue
            d = _Decision.model_validate(player["decision"])
            known, recorded = utc_instant(d.bootstrap_known_at), utc_instant(d.recorded_at)
            stamps.add((known, recorded))
            if (
                len(stamps) != 1
                or not known <= cutoff <= recorded <= exported <= generated
                or utc_instant(player["as_of"]) != cutoff
                or player["season"] != run["season"]
                or type(player["team_code"]) is not int
                or player["team_code"] <= 0
                or d.next_gw != run["gw_from"]
            ):
                raise ValueError("inconsistent player run or timing")
            games = d.recent.games if d.recent else None
            if club_games.setdefault(player["team_code"], games) != games:
                raise ValueError("different recent fixture windows for teammates")
            if d.recent:
                d.recent.check()
            _validate_weeks(
                player,
                d,
                run,
                calendar.get(player["team_code"], {}),
                dated=rule == DATED_SUSPENSION_RULE,
            )
            # Same wire precision and running sum as the existing raw horizon publisher.
            raw = []
            for week, endpoint in zip(d.weeks, horizons[player["code"]], strict=True):
                raw.append(week.raw_xp)
                if (
                    round(math.fsum(raw), dashboard_json._HORIZON_VALUE_DECIMAL_PLACES)
                    != endpoint[1]
                ):
                    raise ValueError("decision xP disagrees with raw player horizon")
        for filename in ("player_forecast_vs_actual.json", "team_forecast_vs_actual.json"):
            registration = _one(documents[filename]["runs"], run_id)
            _match(registration, season=run["season"], gw_from=run["gw_from"], gw_to=run["gw_to"])
            _match(
                registration["component_modes"],
                forecast_role="primary",
                **{"player_components.model": "comet_v3_full_engine"},
            )
            if (
                registration["component_modes"].get("availability.rule") != rule
                or utc_instant(registration["as_of"]) != cutoff
                or utc_instant(registration["created_at"]) != recorded
            ):
                raise ValueError("decision registration timestamp mismatch")


def _verify_bi(
    bi: Path,
    manifest: Data,
    a: ProspectivePointsArtifact,
    digest: str,
    run_id: str,
    players: dict[int, Data],
    calendar: dict[int, dict[int, Data]],
) -> datetime:
    source = dashboard_json._read_source_manifest(bi)
    _match(
        manifest["source"],
        export_content_sha256=source["content_sha256"],
        export_created_at=source["created_at"],
        database_sha256=source["database_sha256"],
        export_schema=source["schema"],
        export_schema_version=source["schema_version"],
        semantic_contract_version=source["semantic_contract_version"],
    )
    m = a.manifest

    def table(name: str) -> pl.DataFrame:
        return dashboard_json._read_source_table(bi, source, name)

    def facts(name: str) -> list[Data]:
        rows = table(name).filter(pl.col("run_id") == run_id).to_dicts()
        for row in rows:
            _match(row, season=m.season, as_of=m.as_of)
        return rows

    runs = table("dim_forecast_run")
    if sorted(runs["run_id"].to_list()) != source["exported_run_ids"] or not set(
        manifest["run_ids"]
    ).issubset(source["exported_run_ids"]):
        raise ValueError("dashboard runs absent from BI export")
    run = _one(runs.filter(pl.col("run_id") == run_id).to_dicts(), run_id)
    _match(
        run,
        artifact_sha256=digest,
        bootstrap_known_at=m.live_inputs.bootstrap_known_at,
        **m.model_dump(
            include={
                "as_of",
                "season",
                "gw_from",
                "gw_to",
                "status",
                "commit_sha",
                "database_sha256",
                "row_count",
                "roster_size",
                "base_seed",
                "monte_carlo_draws",
            }
        ),
    )
    _match(
        {
            "modes": json.loads(run["component_modes"], object_pairs_hook=unique_fields),
            "contracts": json.loads(run["contract_identities"], object_pairs_hook=unique_fields),
        },
        modes=m.component_modes,
        contracts=m.model_dump(mode="json")["contracts"],
    )
    recorded: datetime = run["created_at"]
    if not (
        m.live_inputs.bootstrap_known_at
        <= m.as_of
        <= recorded
        <= utc_instant(source["created_at"])
        <= utc_instant(manifest["generated_at"])
    ):
        raise ValueError("invalid BI recording time")

    clubs: dict[int, int] = {}
    for club in table("dim_team_season").filter(pl.col("season") == m.season).to_dicts():
        if club["team_id"] in clubs or club["team_code"] in clubs.values():
            raise ValueError("ambiguous season club")
        clubs[club["team_id"]] = club["team_code"]

    weeks = {(r.code, r.gw): r for r in a.rows}
    identity = {
        "team_code",
        "position",
        "now_cost",
        "selected_by_percent",
        "availability_status",
        "chance_of_playing",
        "availability_multiplier",
        "cold_start_player",
    }
    for row in facts("fact_forecast_player_gameweek"):
        r = weeks.pop((row["code"], row["gw"]), None)
        if r is None or clubs.get(r.team_id) != r.team_code:
            raise ValueError("unexpected BI player-week or club")
        _match(
            row,
            **r.model_dump(
                include=identity
                | {
                    "team_id",
                    "expected_points",
                    "availability_adjusted_expected_points",
                    "expected_bonus",
                }
            ),
        )
        # players.json is a first-week snapshot. BI retains every week's multiplier.
        fields = identity if r.gw == m.gw_from else identity - {"availability_multiplier"}
        _match(players[r.code], **r.model_dump(include=fields))
        if tuple(json.loads(row["distribution"])) != r.distribution:
            raise ValueError("BI weekly distribution mismatch")
    if weeks:
        raise ValueError("missing BI player-week")

    home = {s.fixture: s for s in a.team_fixture_rows if s.was_home}
    fixtures = table("dim_fixture").filter(
        (pl.col("season") == m.season) & pl.col("fixture").is_in(list(home))
    )
    if fixtures.height != len(home) or set(fixtures["fixture"].to_list()) != home.keys():
        raise ValueError("ambiguous or missing BI fixture")
    for fixture in fixtures.to_dicts():
        side_home = home[fixture["fixture"]]
        _match(
            fixture,
            gw=side_home.gw,
            kickoff_time=side_home.kickoff_time,
            home_team_id=side_home.team_id,
            away_team_id=side_home.opponent_team_id,
            home_team_code=side_home.team_code,
            away_team_code=clubs[side_home.opponent_team_id],
        )
    sides = {(s.team_id, s.fixture): s for s in a.team_fixture_rows}
    side_keys = {(s.team_code, s.fixture) for s in a.team_fixture_rows}
    if {(club, fixture) for club, legs in calendar.items() for fixture in legs} != side_keys:
        raise ValueError("dashboard fixture coverage differs from forecast")
    for side in facts("fact_forecast_team_fixture"):
        s = sides.pop((side["team_id"], side["fixture"]), None)
        if s is None or s.team_code is None or clubs[s.team_id] != s.team_code:
            raise ValueError("unexpected BI fixture side")
        _match(
            side,
            team_code=s.team_code,
            gw=s.gw,
            opponent_team_id=s.opponent_team_id,
            was_home=s.was_home,
        )
        chip = calendar[s.team_code][s.fixture]
        _match(chip, gw=s.gw, opponent_team_code=clubs[s.opponent_team_id], was_home=s.was_home)
        if utc_instant(chip["kickoff_time"]) != s.kickoff_time:
            raise ValueError("fixture kickoff changed")
    legs = {(f.code, f.fixture): f for f in a.player_fixture_rows}
    chips = {(p["code"], c["fixture"]): c for p in players.values() for c in p["fixtures"]}
    for leg in facts("fact_forecast_player_fixture"):
        key = leg["code"], leg["fixture"]
        f = legs.pop(key, None)
        chip = chips.pop(key, None)
        if f is None or chip is None:
            raise ValueError("unexpected BI or missing dashboard player fixture")
        _match(
            leg,
            team_id=f.team_id,
            gw=f.gw,
            opponent_team_id=f.opponent_team_id,
            was_home=f.was_home,
            expected_points=f.expected_points,
        )
        _match(
            chip,
            gw=f.gw,
            opponent_team_code=clubs[f.opponent_team_id],
            was_home=f.was_home,
            expected_points=f.expected_points,
        )
        if utc_instant(chip["kickoff_time"]) != f.kickoff_time:
            raise ValueError("player fixture kickoff changed")
    if sides or legs or chips:
        raise ValueError("unmatched BI or dashboard fixtures")
    return recorded


def _attach(directory: Path, manifest: Data, bi: Path, forecast: Path, database: Path) -> Data:
    payload = forecast.read_bytes()
    digest = _sha256_bytes(payload)
    a = read_evidence_forecast(payload)
    m = a.manifest
    if not is_primary_v3(m):
        raise ValueError("expected primary V3")
    run_id = derive_run_id(m, digest)
    run = _one(manifest["runs"], run_id)
    _match(run, season=m.season, gw_from=m.gw_from, gw_to=m.gw_to)
    if utc_instant(run["as_of"]) != m.as_of:
        raise ValueError("different cutoff")
    path = directory / "players.json"
    doc = json.loads(path.read_bytes(), object_pairs_hook=unique_fields)
    players = {p["code"]: p for p in doc["players"] if p["run_id"] == run_id}
    if set(players) != {r.code for r in a.rows} or any("decision" in p for p in players.values()):
        raise ValueError("inexact or already enriched roster")
    matrix = "fixture_matrix.json"
    calendar = _calendar({matrix: json.loads((directory / matrix).read_bytes())}, run)
    recorded = _verify_bi(bi, manifest, a, digest, run_id, players, calendar)
    bootstrap, recent = load_player_history_evidence(
        database, m, {c: p["team_code"] for c, p in players.items()}
    )
    audit = audit_availability(payload, bootstrap)
    grouped: dict[int, list[Data]] = defaultdict(list)
    for row in audit["rows"]:
        grouped[row["code"]].append(row)
    for code, player in players.items():
        rows = sorted(grouped[code], key=lambda r: r["gw"])
        weeks = []
        for row in rows:
            week = {
                key: row[key]
                for key in (
                    "gw",
                    "schedule",
                    "raw_xp",
                    "if_available_xp",
                    "adjusted_xp",
                    "input_role",
                )
            }
            week["legs"] = [
                {"fixture": leg["fixture"], "date_relation": leg["date_relation"]}
                for leg in row["legs"]
            ]
            weeks.append(week)
        player["decision"] = {
            "schema_version": 1,
            "player_model": audit["player_model"],
            "forecast_role": audit["forecast_role"],
            "recorded_at": recorded.isoformat(),
            "bootstrap_known_at": audit["bootstrap_known_at"],
            "next_gw": audit["bootstrap_next_gw"],
            "notice_kind": rows[0]["notice_kind"],
            "notice_date": rows[0]["notice_date"],
            "recent": recent[code],
            "weeks": weeks,
        }
    data = _canonical_json_bytes(doc)
    path.write_bytes(data)
    manifest["files"]["players.json"]["sha256"] = _sha256_bytes(data)
    manifest["content_sha256"] = dashboard_json._manifest_content_sha256(manifest)
    (directory / "manifest.json").write_bytes(_canonical_json_bytes(manifest))
    return {
        "run_id": run_id,
        "players": len(players),
        **{key: audit["summary"][key] for key in ("player_weeks", "legs", "blanks", "missing")},
    }


def build_decision_copy(
    *, dashboard: Path, bi: Path, forecast: Path, database: Path, output: Path
) -> Data:
    """Install a new validated generation without modifying any retained input."""
    if output.is_symlink() or output.exists():
        raise ValueError("output must be new")
    dashboard = dashboard.resolve(strict=True)
    bi = bi.resolve(strict=True)
    output = output.resolve()
    if output.is_relative_to(dashboard) or output.is_relative_to(bi):
        raise ValueError("output cannot be inside either source directory")
    names = {dashboard_json.MANIFEST_FILENAME, *dashboard_json._FILE_LIST_KEY}
    entries = list(dashboard.iterdir())
    if {entry.name for entry in entries} != names or any(
        entry.is_symlink() or not entry.is_file() for entry in entries
    ):
        raise ValueError("expected a flat dashboard directory with only the approved files")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".v31-") as temp:
        stage = Path(temp) / "copy"
        stage.mkdir()
        for entry in entries:
            shutil.copyfile(entry, stage / entry.name)
        manifest = dashboard_json.validate_dashboard_json(stage)
        result = _attach(stage, manifest, bi, forecast, database)
        dashboard_json.validate_dashboard_json(stage)
        if output.exists() or output.is_symlink():
            raise ValueError("output appeared during build")
        stage.rename(output)
    return result
