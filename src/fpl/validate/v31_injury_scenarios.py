"""Cutoff-bound injury sensitivities. A notice never establishes recovery or selection."""

import hashlib
import json
from collections import defaultdict
from typing import Any, Literal

from fpl.validate.v3_evidence_input import unique_fields, utc_instant
from fpl.validate.v3_fixture_availability import _LONDON, _Bootstrap, _notice

type Selection = int | Literal["all"]
type Overrides = dict[tuple[int, int], float]


def injury_scenarios(
    audit: dict[str, Any], bootstrap: bytes, *, player: Selection, include_day: bool = False
) -> tuple[dict[str, Overrides], dict[str, str]]:
    """Use only the in-process availability audit and verified original player notices."""
    if player != "all" and (type(player) is not int or player <= 0):
        raise ValueError("select all or a positive injured player code")
    if (
        audit.get("audit_version") != "v3.1-fixture-availability"
        or audit.get("bootstrap") != "verified"
        or audit.get("bootstrap_sha256") != hashlib.sha256(bootstrap).hexdigest()
        or audit.get("suspension_evidence") != "not_supplied"
    ):
        raise ValueError("require original verified bootstrap and separate injury audit")
    data = _Bootstrap.model_validate(
        json.loads(bootstrap, object_pairs_hook=unique_fields), strict=True
    )
    clubs = {t.id: t.code for t in data.teams}
    elements = {p.code: p for p in data.elements}
    cutoff = utc_instant(audit["as_of"])
    known = utc_instant(audit["bootstrap_known_at"])
    origin = audit["bootstrap_next_gw"]
    grouped: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for row in audit["rows"]:
        if player == "all" or row["code"] == player:
            grouped[row["code"]].append(row)

    screen: dict[str, str] = {}
    early: Overrides = {}
    delayed: Overrides = {}
    inclusive: Overrides = {}
    for code, rows in grouped.items():
        p = elements[code]
        if p.status != "i":
            continue
        if known > cutoff or any(
            r["club_code"] != clubs[p.team]
            or r["availability_status"] != p.status
            or r["schedule"] != ("scheduled" if r["legs"] else "blank")
            or r["gw"] < origin
            or r["input_role"] != ("next_round" if r["gw"] == origin else "carried_forward")
            for r in rows
        ):
            raise ValueError("inconsistent injury schedule or player identity")
        day = _notice(p, int(audit["season"][:4]))
        if p.chance_of_playing_next_round != 0 or any(
            r["availability_multiplier"] != 0 for r in rows
        ):
            reason = "no_explicit_zero"
        elif day is None or p.news_added is None or p.news_added > known:
            reason = "unverified_notice"
        elif day < cutoff.astimezone(_LONDON).date():
            reason = "stale_notice"
        else:
            legs = sorted(
                (utc_instant(leg["kickoff"]), leg["fixture"])
                for r in rows
                if r["gw"] > origin
                for leg in r["legs"]
            )
            eligible = [fixture for time, fixture in legs if time.astimezone(_LONDON).date() > day]
            same_day = [f for t, f in legs if include_day and t.astimezone(_LONDON).date() == day]
            reason = "included" if eligible or same_day else "no_later_fixture"
            inclusive.update({(fixture, code): 1.0 for fixture in same_day})
            early.update({(fixture, code): 1.0 for fixture in eligible})
            delayed.update({(fixture, code): 1.0 for fixture in eligible[1:]})
        screen[str(code)] = reason
    if player != "all" and not (early or inclusive):
        raise ValueError(screen.get(str(player), "select an injured player in the forecast"))
    cases = {"if_fit_after_notice": early, "if_fit_one_later": delayed}
    if include_day:
        cases["if_fit_on_or_after"] = early | inclusive
    return {label: changes for label, changes in cases.items() if changes}, screen
