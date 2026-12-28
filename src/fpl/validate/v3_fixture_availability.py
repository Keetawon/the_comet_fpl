"""Offline, cutoff-bound interpretation of the original V3 availability overlay."""

import hashlib
import json
import re
from collections import defaultdict
from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, PositiveInt

from fpl.artifacts.prospective_points import (
    ForecastArtifactRow,
    ProspectivePointsArtifact,
    gameweek_multiplier,
)
from fpl.availability import DATED_SUSPENSION_RULE, LONDON, ban_end, cleared, notice_date
from fpl.validate.v3_evidence_input import (
    is_primary_v3,
    read_evidence_forecast,
    unique_fields,
    utc_instant,
)

_LONDON = LONDON
type Data = dict[str, Any]
Instant = Annotated[datetime, BeforeValidator(utc_instant)]
Reference = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}$")]


class _Event(BaseModel):
    id: PositiveInt
    is_next: bool


class _Team(BaseModel):
    id: PositiveInt
    code: PositiveInt


class _Element(BaseModel):
    code: PositiveInt
    team: PositiveInt
    status: str
    chance_of_playing_next_round: float | None
    news: str | None = None
    news_added: Instant | None = None


class _Bootstrap(BaseModel):
    events: list[_Event]
    teams: list[_Team]
    elements: list[_Element]


class _Proof(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class _Decision(_Proof):
    fixture: PositiveInt
    opponent_code: PositiveInt
    kickoff: Instant
    decision: Literal["eligible", "suspended", "unknown"]
    remaining_before: int | None = Field(ge=0)


class _Version(_Proof):
    code: PositiveInt
    club_code: PositiveInt
    ban_id: Reference
    source_id: Reference
    known_at: Instant
    reason: Literal["red_card", "yellow_cards", "other", "unknown"]
    competition: str
    applicable_ban_verified: bool
    competition_verified: bool
    intervening_schedule_verified: bool
    withdrawn: bool = False
    decisions: list[_Decision]


class _Evidence(_Proof):
    schema_id: Literal["v3.1-suspensions"] = Field(alias="schema")
    season: str
    forecast_sha256: str
    versions: list[_Version]


def _bootstrap(raw: bytes, a: ProspectivePointsArtifact) -> dict[int, _Element]:
    live = a.manifest.live_inputs
    if hashlib.sha256(raw).hexdigest() != live.bootstrap_payload_sha256:
        raise ValueError("bootstrap SHA-256 does not match forecast")
    data = _Bootstrap.model_validate(json.loads(raw, object_pairs_hook=unique_fields), strict=True)
    teams = {t.id: t.code for t in data.teams}
    players = {p.code: p for p in data.elements}
    if (
        len(teams) != len(data.teams)
        or len(set(teams.values())) != len(teams)
        or len(players) != len(data.elements)
        or len({e.id for e in data.events}) != len(data.events)
        or [e.id for e in data.events if e.is_next] != [a.manifest.gw_from]
    ):
        raise ValueError("bootstrap duplicate identity or incorrect next gameweek")
    for row in a.rows:
        p = players.get(row.code)
        if (
            p is None
            or p.team != row.team_id
            or teams.get(p.team) != row.team_code
            or p.status != row.availability_status
            or p.chance_of_playing_next_round != row.chance_of_playing
            or (p.news_added is not None and p.news_added > live.bootstrap_known_at)
        ):
            raise ValueError(f"bootstrap player identity, status or time mismatch for {row.code}")
    if any(teams.get(s.team_id) != s.team_code for s in a.team_fixture_rows):
        raise ValueError("bootstrap team identity mismatch")
    return players


def _notice(p: _Element | None, year: int) -> date | None:
    return notice_date(p.status, p.news, year) if p else None


def _original_multiplier(status: str, chance: float | None) -> float:
    """Pinned saved V3 convention. ForecastArtifactRow bounds explicit chance to [0, 100]."""
    if chance is not None:
        return chance / 100
    if status == "a":
        return 1.0
    return 0.0 if status in {"i", "s", "u", "n"} else 0.5


def _schedule(a: ProspectivePointsArtifact, year: int, players: dict[int, _Element]) -> None:
    """Reconcile both published sides and each player leg before accepting a decision."""
    rule = a.manifest.component_modes.get("availability.rule")
    if rule not in {None, DATED_SUSPENSION_RULE}:
        raise ValueError("unknown availability rule")
    legs = {(leg.fixture, leg.code): leg for leg in a.player_fixture_rows}
    sides = {(s.fixture, s.team_id): s for s in a.team_fixture_rows}
    roster: dict[int, tuple[object, ...]] = {}
    clubs: dict[int, int] = {}
    for row in a.rows:
        if not row.team_code or row.team_code < 1:
            raise ValueError("forecast requires permanent club codes")
        original = _original_multiplier(row.availability_status, row.chance_of_playing)
        expected = original
        if (
            rule == DATED_SUSPENSION_RULE
            and row.fixture_ids
            and row.availability_status in {"s", "n"}
            and row.chance_of_playing == 0
        ):
            if row.code not in players:
                raise ValueError("dated availability requires the bound bootstrap")
            p = players[row.code]
            end = ban_end(p.status, p.chance_of_playing_next_round, p.news, year)
            if end is not None:
                inputs = []
                for fixture in row.fixture_ids:
                    leg = legs[fixture, row.code]
                    mult = float(cleared(leg.kickoff_time, end))
                    if not mult and (
                        leg.distribution[0] != 1 or any(leg.distribution[1:]) or leg.expected_bonus
                    ):
                        raise ValueError("banned leg must be a point mass at zero")
                    inputs.append((mult, leg.distribution, leg.expected_bonus))
                expected = gameweek_multiplier(original, inputs)
        if row.availability_multiplier != expected:
            raise ValueError("forecast availability overlay conflicts with original chance")
        key = (
            row.team_code,
            row.position,
            row.availability_status,
            row.chance_of_playing,
            original,
        )
        if (
            roster.setdefault(row.code, key) != key
            or clubs.setdefault(row.team_id, row.team_code) != row.team_code
        ):
            raise ValueError("forecast roster identity or original overlay changed")
    if not roster or len(roster) != a.manifest.roster_size:
        raise ValueError("forecast roster code mismatch")
    if len(sides) != 2 * a.manifest.fixture_count:
        raise ValueError("missing forecast fixture sides")
    slots: set[tuple[int, datetime]] = set()
    for s in sides.values():
        other = sides.get((s.fixture, s.opponent_team_id))
        day = s.kickoff_time.astimezone(_LONDON).date()
        if (
            other is None
            or other.opponent_team_id != s.team_id
            or other.was_home == s.was_home
            or (other.gw, other.kickoff_time) != (s.gw, s.kickoff_time)
            or s.kickoff_time <= a.manifest.as_of
            or not date(year, 7, 1) <= day < date(year + 1, 7, 1)
            or not s.team_code
            or s.team_code < 1
            or clubs.setdefault(s.team_id, s.team_code) != s.team_code
        ):
            raise ValueError("forecast fixture side or kickoff mismatch")
        slot = (s.team_code, s.kickoff_time)
        if slot in slots:
            raise ValueError("forecast has simultaneous fixtures for the same club")
        slots.add(slot)
    if len(set(clubs.values())) != len(clubs):
        raise ValueError("conflicting club codes")
    for leg in a.player_fixture_rows:
        side = sides.get((leg.fixture, leg.team_id))
        if (
            not side
            or side.opponent_team_id != leg.opponent_team_id
            or side.was_home != leg.was_home
            or (side.gw, side.kickoff_time) != (leg.gw, leg.kickoff_time)
            or side.team_code != leg.team_code
            or roster[leg.code][:2] != (leg.team_code, leg.position)
        ):
            raise ValueError("forecast player leg mismatch")


def _versions(
    raw: bytes | None, a: ProspectivePointsArtifact, digest: str
) -> dict[int, list[_Version]]:
    grouped: dict[int, list[_Version]] = defaultdict(list)
    if raw is not None:
        data = _Evidence.model_validate(json.loads(raw, object_pairs_hook=unique_fields))
        if (data.season, data.forecast_sha256) != (a.manifest.season, digest):
            raise ValueError("evidence forecast hash or season mismatch")
        codes = {r.code for r in a.rows}
        for item in data.versions:
            if item.known_at <= a.manifest.as_of:
                if item.code not in codes:
                    raise ValueError("evidence player code outside roster")
                grouped[item.code].append(item)
    return grouped


def _resolve(
    versions: list[_Version],
    row: ForecastArtifactRow,
    schedule: dict[int, tuple[datetime, int]],
    verified: bool,
) -> tuple[str, _Version | None, dict[int, _Decision]]:
    # Replace the whole player's snapshot. A withdrawal or omission cannot revive old proof.
    if not verified:
        return "unverified_bootstrap", None, {}
    if row.availability_status != "s":
        return "other_status", None, {}
    if not versions:
        return "no_cutoff_proof", None, {}
    latest = max(v.known_at for v in versions)
    chosen = [v for v in versions if v.known_at == latest]
    if (
        len(chosen) != 1
        or len({(v.ban_id, v.club_code, v.reason, v.competition) for v in versions}) != 1
    ):
        return "conflicting_versions", None, {}
    v = chosen[0]
    if v.withdrawn:
        return "withdrawn", v, {}
    if (
        v.club_code != row.team_code
        or v.competition != "EPL"
        or not v.applicable_ban_verified
        or not v.competition_verified
        or not v.intervening_schedule_verified
        or v.reason == "unknown"
        or row.availability_multiplier != 0
    ):
        return "unverified_ban", v, {}
    by_fixture = {d.fixture: d for d in v.decisions}
    if len(by_fixture) != len(v.decisions) or any(
        schedule.get(d.fixture) != (d.kickoff, d.opponent_code) for d in v.decisions
    ):
        return "schedule_mismatch", v, {}
    # Even an explicit later EPL decision needs uninterrupted coverage through that leg.
    if by_fixture:
        through = max(d.kickoff for d in v.decisions)
        if any(f not in by_fixture and t <= through for f, (t, _) in schedule.items()):
            return "incomplete_proof", v, {}
    previous = None
    for d in sorted(v.decisions, key=lambda item: item.kickoff):
        n = d.remaining_before
        if n is None or d.decision == "unknown":
            return "incomplete_proof", v, {}
        if (n == 0) != (d.decision == "eligible") or (previous is not None and n > previous):
            return "contradictory_proof", v, {}
        previous = n
    return "caller_supplied", v, by_fixture


def audit_availability(
    forecast: bytes,
    bootstrap: bytes | None = None,
    evidence: bytes | None = None,
    *,
    code: int | None = None,
) -> Data:
    """Keep player-week projections immutable, even with an explicit clearance."""
    a = read_evidence_forecast(forecast)
    m = a.manifest
    live = m.live_inputs
    modes = m.component_modes
    if not is_primary_v3(m):
        raise ValueError("requires a primary comet_v3_full_engine forecast")
    if not re.fullmatch(r"[1-9][0-9]{3}-[0-9]{2}", m.season):
        raise ValueError("invalid forecast season")
    year = int(m.season[:4])
    if year >= 9999 or int(m.season[-2:]) != (year + 1) % 100 or m.gw_to > 38:
        raise ValueError("invalid forecast season or horizon")
    if live.bootstrap_known_at > m.as_of or not live.bootstrap_capture_id.strip():
        raise ValueError("late or unidentified bootstrap")
    if (
        m.schema_version < 2
        or not live.schedule_capture_ids
        or not all(x.strip() for x in live.schedule_capture_ids)
    ):
        raise ValueError("requires saved fixture rows and schedule capture identity")
    digest = hashlib.sha256(forecast).hexdigest()
    players = _bootstrap(bootstrap, a) if bootstrap is not None else {}
    _schedule(a, year, players)
    versions = _versions(evidence, a, digest)
    calendar: dict[int, dict[int, tuple[datetime, int]]] = defaultdict(dict)
    team_codes = {s.team_id: s.team_code for s in a.team_fixture_rows}
    expected: dict[tuple[int, int], set[int]] = defaultdict(set)
    for side in a.team_fixture_rows:
        expected[side.team_id, side.gw].add(side.fixture)
        opponent = team_codes[side.opponent_team_id]
        if opponent is None:
            raise ValueError("missing opponent code")
        calendar[side.team_id][side.fixture] = (side.kickoff_time, opponent)
    rows: list[Data] = []
    affected = set()
    after = {"injury": 0, "suspension": 0, "parent_club": 0}
    for row in a.rows:
        complete = set(row.fixture_ids) == expected[row.team_id, row.gw]
        if (
            complete
            and not row.fixture_ids
            and (
                row.distribution[0] != 1
                or any(row.distribution[1:])
                or row.expected_points != 0
                or row.availability_adjusted_expected_points != 0
                or row.expected_bonus != 0
            )
        ):
            raise ValueError("confirmed blank must have zero points and bonus")
        if code is not None and row.code != code:
            continue
        p = players.get(row.code)
        notice = _notice(p, year)
        kind = None
        if notice and p:
            kind = {"s": "suspension", "n": "parent_club"}.get(p.status, "injury")
        input_role = (
            "unverified" if not p else "next_round" if row.gw == m.gw_from else "carried_forward"
        )
        reason, v, decisions = _resolve(
            versions.get(row.code, []), row, calendar[row.team_id], p is not None
        )
        legs = []
        for fixture in row.fixture_ids:
            kickoff, opponent = calendar[row.team_id][fixture]
            day = kickoff.astimezone(_LONDON).date()
            relation = "unknown"
            if notice and kind:
                relation = "before" if day < notice else "on" if day == notice else "after"
                if relation == "after" and row.availability_multiplier == 0:
                    after[kind] += 1
            d = decisions.get(fixture) if complete else None
            status = d.decision if d else "unknown"
            basis = (
                "missing_schedule"
                if not complete
                else "missing_leg"
                if not d and reason == "caller_supplied"
                else reason
            )
            legs.append(
                {
                    "fixture": fixture,
                    "opponent_code": opponent,
                    "kickoff": kickoff.isoformat(),
                    "league_date": day.isoformat(),
                    "date_relation": relation,
                    "eligibility": status,
                    "basis": basis,
                    "remaining_before": d.remaining_before if d else None,
                    "input_changed": status == "eligible",
                }
            )
        changed = any(leg["input_changed"] for leg in legs)
        if legs and row.availability_multiplier < 1:
            affected.add(row.code)
        conditional_basis = "stored" if row.availability_multiplier else "no_available_trials"
        if not complete:
            conditional_basis = "missing_coverage"
        rows.append(
            {
                "code": row.code,
                "club_code": row.team_code,
                "gw": row.gw,
                "schedule": "missing" if not complete else "scheduled" if legs else "blank",
                "raw_xp": row.expected_points,
                "adjusted_xp": row.availability_adjusted_expected_points,
                "if_available_xp": row.expected_points if conditional_basis == "stored" else None,
                "conditional_basis": conditional_basis,
                "availability_status": row.availability_status,
                "chance_of_playing": row.chance_of_playing,
                "availability_multiplier": row.availability_multiplier,
                "input_role": input_role,
                "uncertain": not p or p.status != "a" or row.availability_multiplier < 1,
                "notice_kind": kind,
                "notice_date": notice.isoformat() if notice else None,
                "source": v.model_dump(mode="json", exclude={"decisions"}) if v else None,
                "legs": legs,
                "requires_new_simulation": changed,
            }
        )
    if not rows:
        raise ValueError("player code not in forecast roster")
    return {
        "audit_version": "v3.1-fixture-availability",
        "season": m.season,
        "forecast_sha256": digest,
        "as_of": m.as_of.isoformat(),
        "forecast_role": modes["forecast_role"],
        "player_model": modes["player_components.model"],
        "bootstrap": "verified" if players else "not_supplied",
        "bootstrap_next_gw": m.gw_from if players else None,
        "bootstrap_known_at": live.bootstrap_known_at.isoformat(),
        "bootstrap_sha256": live.bootstrap_payload_sha256,
        "schedule_capture_ids": list(live.schedule_capture_ids),
        "suspension_evidence": "caller_supplied" if evidence is not None else "not_supplied",
        "interpretation": "Dates are advisory. Eligibility does not imply minutes or points.",
        "summary": {
            "player_weeks": len(rows),
            "legs": sum(len(r["legs"]) for r in rows),
            "affected_codes": sorted(affected),
            "zero_after_notice": after,
            "requires_new_simulation": sum(r["requires_new_simulation"] for r in rows),
            "blanks": sum(r["schedule"] == "blank" for r in rows),
            "missing": sum(r["schedule"] == "missing" for r in rows),
        },
        "rows": rows,
    }
