"""Attach cutoff-known venue observations to a new, verified local V3 dashboard."""

import json
import re
import shutil
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Any

from fpl.artifacts.prospective_points import ProspectivePointsArtifact
from fpl.publish import dashboard_json
from fpl.publish.dashboard_refresh import _public_metadata
from fpl.publish.export import _canonical_json_bytes, _sha256_bytes
from fpl.publish.v31_matchup_profiles import validate_profiles, venue_profiles
from fpl.publish.v31_matchup_sources import MatchupSources, read_matchup_sources
from fpl.publish.v31_player_decisions import Documents, _calendar, _match, _one
from fpl.storage.ledger import derive_run_id
from fpl.validate.v3_evidence_input import (
    is_primary_v3,
    read_evidence_forecast,
    unique_fields,
    utc_instant,
)

type Data = dict[str, Any]
type Calendar = dict[int, dict[int, Data]]
_MATRIX = dashboard_json.FIXTURE_MATRIX_FILENAME
_REGISTRATIONS = ("player_forecast_vs_actual.json", "team_forecast_vs_actual.json")
_SHARED = {"bootstrap_known_at", "source_sha256", "last_final_gw", "revised_kickoffs"}
_FIELDS = _SHARED | {
    "schema_version",
    "competition",
    "run_id",
    "season",
    "team_code",
    "as_of",
    "home",
    "away",
}


def _registration(documents: Documents, run: Data) -> Data:
    first, second = (_one(documents[name]["runs"], run["run_id"]) for name in _REGISTRATIONS)
    _match(first, season=run["season"], gw_from=run["gw_from"], gw_to=run["gw_to"])
    _match(
        first["component_modes"],
        forecast_role="primary",
        **{"player_components.model": "comet_v3_full_engine"},
    )
    _match(
        second, **{k: first[k] for k in ("season", "gw_from", "gw_to", "status", "component_modes")}
    )
    if any(
        utc_instant(row["as_of"]) != utc_instant(run["as_of"]) for row in (first, second)
    ) or utc_instant(first["created_at"]) != utc_instant(second["created_at"]):
        raise ValueError("inconsistent forecast registration")
    return first


def _fixtures(calendar: Calendar) -> None:
    pairs: dict[int, list[tuple[int, Data]]] = defaultdict(list)
    for club, fixtures in calendar.items():
        for fixture, leg in fixtures.items():
            if (
                fixture <= 0
                or type(leg["opponent_team_code"]) is not int
                or type(leg["was_home"]) is not bool
            ):
                raise ValueError("invalid fixture identity")
            pairs[fixture].append((club, leg))
    if not pairs:
        raise ValueError("missing team fixtures")
    for pair in pairs.values():
        (club, a), (other, b) = pair
        _match(a, opponent_team_code=other, gw=b["gw"], was_home=not b["was_home"])
        _match(b, opponent_team_code=club)
        if utc_instant(a["kickoff_time"]) != utc_instant(b["kickoff_time"]):
            raise ValueError("different fixture times")


def validate_matchups(documents: Documents, manifest: Data) -> None:
    """Validate a complete league per enriched run, without access to local inputs."""
    teams = documents[_MATRIX]["teams"]
    for run_id in {t["run_id"] for t in teams if "matchup" in t}:
        run = _one(manifest["runs"], run_id)
        registered = _registration(documents, run)
        calendar = _calendar(documents, run)
        _fixtures(calendar)
        profiles = {}
        shared: Data = {}
        for t in teams:
            if t["run_id"] != run_id:
                continue
            club = t["team_code"]
            p = t["matchup"]
            if (
                not isinstance(p, dict)
                or p.keys() != _FIELDS
                or type(p["schema_version"]) is not int
                or type(p["team_code"]) is not int
            ):
                raise ValueError("unexpected matchup fields or identity")
            _match(
                p,
                schema_version=1,
                competition="EPL",
                run_id=run_id,
                season=run["season"],
                team_code=club,
            )
            if utc_instant(p["as_of"]) != utc_instant(run["as_of"]):
                raise ValueError("different matchup cutoff")
            for key in _SHARED:
                value = p[key]
                if shared.setdefault(key, value) != value or type(shared[key]) is not type(value):
                    raise ValueError("mixed matchup evidence")
            profiles[club] = {"home": p["home"], "away": p["away"]}
        validate_profiles(profiles)
        known = utc_instant(shared["bootstrap_known_at"])
        recorded = utc_instant(registered["created_at"])
        if not (
            known
            <= utc_instant(run["as_of"])
            <= recorded
            <= utc_instant(manifest["source"]["export_created_at"])
            <= utc_instant(manifest["generated_at"])
        ):
            raise ValueError("invalid evidence timing")
        if not re.fullmatch("[0-9a-f]{64}", shared["source_sha256"]) or not re.fullmatch(
            "[0-9a-f]{64}", run_id
        ):
            raise ValueError("invalid matchup provenance")
        games = sum(p["home"]["attack"]["games"] for p in profiles.values())
        last = shared["last_final_gw"]
        revised = shared["revised_kickoffs"]
        if (
            (last is None) != (games == 0)
            or (last is not None and (type(last) is not int or not 1 <= last <= 38))
            or type(revised) is not int
            or not 0 <= revised <= games
        ):
            raise ValueError("invalid matchup coverage")
        for player in documents["players.json"]["players"]:
            if player["run_id"] != run_id:
                continue
            if (
                type(player["team_code"]) is not int
                or player["team_code"] not in profiles
                or utc_instant(player["as_of"]) != utc_instant(run["as_of"])
            ):
                raise ValueError("inconsistent player identity")
            if (
                "decision" in player
                and utc_instant(player["decision"]["bootstrap_known_at"]) != known
            ):
                raise ValueError("different player and matchup captures")


def _forecast(calendar: Calendar, a: ProspectivePointsArtifact, sources: MatchupSources) -> None:
    clubs = sources.team_codes
    remaining = {
        (club, fixture): leg for club, legs in calendar.items() for fixture, leg in legs.items()
    }
    if not remaining:
        raise ValueError("missing team fixtures")
    for side in a.team_fixture_rows:
        if side.team_code is None or clubs.get(side.team_id) != side.team_code:
            raise ValueError("unknown or ambiguous forecast club")
        if side.fixture in sources.kickoffs:
            raise ValueError("already finalized forecast fixture")
        pairing = (side.team_id, side.opponent_team_id)
        captured = sources.fixture_teams.get(side.fixture)
        if captured is not None and captured != (pairing if side.was_home else pairing[::-1]):
            raise ValueError("conflicting forecast fixture identity")
        leg = remaining.pop((side.team_code, side.fixture), None)
        if (
            leg is None
            or side.opponent_team_id not in clubs
            or utc_instant(leg["kickoff_time"]) != side.kickoff_time
        ):
            raise ValueError("missing or changed forecast fixture")
        _match(
            leg,
            gw=side.gw,
            opponent_team_code=clubs[side.opponent_team_id],
            was_home=side.was_home,
            lambda_for=side.lambda_for,
            lambda_against=side.lambda_against,
            probability_clean_sheet=side.probability_clean_sheet,
            stage_a_league_average_team=side.stage_a_league_average_team,
        )
    if remaining:
        raise ValueError("unexpected forecast fixtures")
    for row in a.rows:
        if row.team_code is None or clubs.get(row.team_id) != row.team_code:
            raise ValueError("inconsistent forecast player club")
    for player in a.player_fixture_rows:
        if player.team_code is None or clubs.get(player.team_id) != player.team_code:
            raise ValueError("inconsistent forecast player club")
        fixture = calendar[player.team_code].get(player.fixture)
        if (
            not fixture
            or clubs.get(player.opponent_team_id) != fixture["opponent_team_code"]
            or player.was_home != fixture["was_home"]
        ):
            raise ValueError("conflicting player forecast fixture identity")


def _actuals(teams: list[Data], season: str, sources: MatchupSources) -> None:
    sides = {(s.fixture, s.club): s for s in sources.sides}
    pairings = {(s.club, s.opponent, s.home) for s in sources.sides}
    for team in teams:
        if team["season"] != season:
            continue
        for row in team["actuals"]:
            fixture = row["fixture"]
            if fixture not in sources.kickoffs:
                if (team["team_code"], row["opponent_team_code"], row["was_home"]) in pairings:
                    raise ValueError("different fixture for the same EPL pairing")
                continue
            side = sides.get((fixture, team["team_code"]))
            if not side or utc_instant(row["kickoff_time"]) != sources.kickoffs[fixture]:
                raise ValueError("different finalized fixture")
            _match(
                row,
                gw=side.gw,
                opponent_team_code=side.opponent,
                was_home=side.home,
                goals_for=side.goals,
                goals_against=side.conceded,
            )


def _attach(directory: Path, manifest: Data, forecast: Path, database: Path, archive: Path) -> Data:
    payload = forecast.read_bytes()
    a = read_evidence_forecast(payload)
    m = a.manifest
    if not is_primary_v3(m):
        raise ValueError("expected primary V3")
    run_id = derive_run_id(m, _sha256_bytes(payload))
    run = _one(manifest["runs"], run_id)
    _match(run, season=m.season, gw_from=m.gw_from, gw_to=m.gw_to)
    if utc_instant(run["as_of"]) != m.as_of:
        raise ValueError("different forecast cutoff")
    docs = {
        name: json.loads((directory / name).read_bytes(), object_pairs_hook=unique_fields)
        for name in (_MATRIX, *_REGISTRATIONS, "team_actuals.json", "players.json")
    }
    registration = _registration(docs, run)
    _match(registration, status=m.status)
    projected = dict(m.component_modes)
    _public_metadata({"component_modes": projected}, set())
    if registration["component_modes"] not in (m.component_modes, projected):
        raise ValueError("different forecast modes or provenance")
    roster = {
        p["code"]: p["team_code"] for p in docs["players.json"]["players"] if p["run_id"] == run_id
    }
    if len(roster) != m.roster_size or any(roster.get(r.code) != r.team_code for r in a.rows):
        raise ValueError("different forecast roster or club")
    calendar = _calendar(docs, run)
    teams = [t for t in docs[_MATRIX]["teams"] if t["run_id"] == run_id]
    if any("matchup" in t for t in teams):
        raise ValueError("run already enriched")
    evidence = read_matchup_sources(database, m, archive)
    if set(evidence.clubs) != calendar.keys():
        raise ValueError("different original clubs")
    _forecast(calendar, a, evidence)
    _actuals(docs["team_actuals.json"]["teams"], m.season, evidence)
    profiles = venue_profiles(evidence.clubs, evidence.sides, evidence.historical)
    for team in teams:
        code = team["team_code"]
        team["matchup"] = {
            "schema_version": 1,
            "competition": "EPL",
            "run_id": run_id,
            "season": m.season,
            "team_code": code,
            "as_of": m.as_of.isoformat(),
            "bootstrap_known_at": m.live_inputs.bootstrap_known_at.isoformat(),
            "source_sha256": evidence.source_sha256,
            "last_final_gw": evidence.last_final_gw,
            "revised_kickoffs": evidence.revised_kickoffs,
            **profiles[code],
        }
    data = _canonical_json_bytes(docs[_MATRIX])
    (directory / _MATRIX).write_bytes(data)
    manifest["files"][_MATRIX]["sha256"] = _sha256_bytes(data)
    manifest["content_sha256"] = dashboard_json._manifest_content_sha256(manifest)
    (directory / "manifest.json").write_bytes(_canonical_json_bytes(manifest))
    return {
        "run_id": run_id,
        "clubs": len(profiles),
        "fixtures": len(evidence.kickoffs),
        "last_final_gw": evidence.last_final_gw,
        "revised_kickoffs": evidence.revised_kickoffs,
    }


def build_matchup_copy(
    *, dashboard: Path, forecast: Path, database: Path, archive: Path, output: Path
) -> Data:
    """Validate a flat generation, enrich only its staged copy, then install once."""
    if output.is_symlink() or output.exists():
        raise ValueError("output must be new")
    dashboard = dashboard.resolve(strict=True)
    archive = archive.resolve(strict=True)
    output = output.resolve()
    if not archive.is_dir() or output.is_relative_to(dashboard) or output.is_relative_to(archive):
        raise ValueError("expected an archive directory and separate output")
    names = {dashboard_json.MANIFEST_FILENAME, *dashboard_json._FILE_LIST_KEY}
    entries = list(dashboard.iterdir())
    if {entry.name for entry in entries} != names or any(
        entry.is_symlink() or not entry.is_file() for entry in entries
    ):
        raise ValueError("expected a flat dashboard generation")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".v31-") as temp:
        stage = Path(temp) / "copy"
        stage.mkdir()
        for entry in entries:
            shutil.copyfile(entry, stage / entry.name)
        manifest = dashboard_json.validate_dashboard_json(stage)
        result = _attach(stage, manifest, forecast, database, archive)
        dashboard_json.validate_dashboard_json(stage)
        if output.exists() or output.is_symlink():
            raise ValueError("output appeared during build")
        stage.rename(output)
    return result
