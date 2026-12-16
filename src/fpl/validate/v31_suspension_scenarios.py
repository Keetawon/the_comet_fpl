"""Conditional suspension sensitivities over an in-process V3.1 availability audit.

Caller attestations are not authenticated. A 1.0 override assumes fitness for the
scenario and leaves selection, minutes and returns to the simulator.
"""

import hashlib
import json
from collections import defaultdict
from datetime import datetime
from typing import Any

from fpl.validate.v3_evidence_input import unique_fields, utc_instant
from fpl.validate.v3_fixture_availability import _LONDON, _Bootstrap, _Element, _notice

type Row = dict[str, Any]
type Overrides = dict[tuple[int, int], float]


def _attested(
    rows: list[Row], legs: list[Row], player: _Element, cutoff: datetime, year: int
) -> Overrides:
    source = rows[0]["source"]
    notice = _notice(player, year)
    if (
        not source
        or any(r["source"] != source for r in rows)
        or source["reason"] not in ("red_card", "yellow_cards")
        or source["code"] != player.code
        or source["club_code"] != rows[0]["club_code"]
        or source["withdrawn"]
        or source["competition"] != "EPL"
        or not source["source_id"]
        or not source["applicable_ban_verified"]
        or not source["competition_verified"]
        or not source["intervening_schedule_verified"]
        or not notice
        or not player.news_added
        or not player.news_added <= utc_instant(source["known_at"]) <= cutoff
        or not legs
        or not legs[0]["remaining_before"]
    ):
        return {}
    changes = {}
    for index, leg in enumerate(legs):
        remaining = max(0, legs[0]["remaining_before"] - index)
        if (
            leg["basis"] != "caller_supplied"
            or leg["remaining_before"] != remaining
            or leg["eligibility"] != ("suspended" if remaining else "eligible")
        ):
            return {}
        if not remaining:
            # An advisory date can veto an early clearance, never establish it.
            if utc_instant(leg["kickoff"]).astimezone(_LONDON).date() < notice:
                return {}
            changes[leg["fixture"], player.code] = 1.0
    return changes


def suspension_scenarios(
    audit: dict[str, Any], bootstrap: bytes, *, what_if_code: int | None = None
) -> dict[str, Overrides]:
    """Consume audit_availability output directly. Omitted legs keep original inputs."""
    if (
        audit.get("audit_version") != "v3.1-fixture-availability"
        or audit.get("bootstrap") != "verified"
        or audit.get("bootstrap_sha256") != hashlib.sha256(bootstrap).hexdigest()
    ):
        raise ValueError("expected the original verified bootstrap and V3.1 audit")
    explicit = what_if_code is not None
    if explicit and audit["suspension_evidence"] != "not_supplied":
        raise ValueError("cannot mix what-if and caller evidence")
    if not explicit and audit["suspension_evidence"] != "caller_supplied":
        return {}
    data = _Bootstrap.model_validate(
        json.loads(bootstrap, object_pairs_hook=unique_fields), strict=True
    )
    clubs = {t.id: t.code for t in data.teams}
    players = {p.code: p for p in data.elements}
    cutoff = utc_instant(audit["as_of"])
    grouped: dict[int, list[Row]] = defaultdict(list)
    for row in audit["rows"]:
        grouped[row["code"]].append(row)
    changes: Overrides = {}
    for code, rows in grouped.items():
        if explicit and (type(what_if_code) is not int or code != what_if_code):
            continue
        player = players[code]
        if player.status != "s" or any(
            r["club_code"] != clubs[player.team]
            or r["availability_status"] != "s"
            or r["availability_multiplier"] != 0
            or r["schedule"] not in ("blank", "scheduled")
            for r in rows
        ):
            continue
        legs = sorted(
            (leg for r in rows for leg in r["legs"]),
            key=lambda leg: utc_instant(leg["kickoff"]),
        )
        if explicit:
            return {
                f"if_fit_after_{n}": {(leg["fixture"], code): 1.0 for leg in legs[n:]}
                for n in (1, 2)
                if len(legs) > n
            }
        changes.update(_attested(rows, legs, player, cutoff, int(audit["season"][:4])))
    if explicit:
        raise ValueError("select a suspended player with zero availability and complete schedule")
    return {"if_fit_on_attested_legs": changes} if changes else {}
