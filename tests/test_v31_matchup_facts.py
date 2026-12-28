"""Cutoff regressions using synthetic official versions and actual SDP staging."""

from datetime import timedelta

import pytest

from fpl.storage.db import initialise
from fpl.storage.v31_matchup_facts import MatchSide, load_matchup_facts
from fpl.transform.pl_sdp import land_payload

from .test_pl_sdp_revision_pit import _raw, _rebuild
from .test_pl_sdp_transform import (
    LIVE_FIXTURE,
    LIVE_KICKOFF,
    LIVE_SEASON,
    _seed_live_fixture_capture,
)
from .test_sdp_primary import METRICS

MATCH = 400101
KNOWN = LIVE_KICKOFF + timedelta(days=1)
LATER = KNOWN + timedelta(hours=1)


def _stats(con, when, home, away):
    body = [
        {"teamId": club, "side": side, "stats": {**METRICS, **fields}}
        for club, side, fields in [(3, "Home", home), (8, "Away", away)]
    ]
    raw = _raw("match_stats", body, when, MATCH)
    land_payload(con, raw, season=LIVE_SEASON, sdp_match_id=MATCH)
    return raw.sha256


@pytest.fixture
def history():
    with initialise(":memory:") as con:
        _seed_live_fixture_capture(
            con,
            capture_id="original",
            known_at=KNOWN,
            match_pulse_id=999101,
            kickoff=LIVE_KICKOFF,
            home_score=2,
            away_score=1,
            home_team_pulse_id=1,
            away_team_pulse_id=4,
        )
        game = {
            "id": MATCH,
            "competitionId": 8,
            "season": {"id": 2026},
            "matchweek": 1,
            "kickoff": {"millis": int(LIVE_KICKOFF.timestamp() * 1000)},
            "status": "COMPLETE",
            "teams": [{"team": {"id": 3}}, {"team": {"id": 8}}],
            "score": {"homeScore": 2, "awayScore": 1},
        }
        land_payload(con, _raw("matches", {"content": [game]}, KNOWN), season=LIVE_SEASON)
        digest = _stats(con, KNOWN, {"shotFastbreak": 0, "attFastbreak": 0}, {"attFastbreak": 2})
        _rebuild(con, season=LIVE_SEASON, season_id=2026)
        yield con, digest


def _read(con, when=KNOWN):
    return load_matchup_facts(con, season=LIVE_SEASON, cutoff=when)


def test_exact_payload_at_inclusive_cutoff_and_later_revision(history):
    con, digest = history
    before = _read(con)
    assert before == (
        MatchSide(LIVE_SEASON, LIVE_FIXTURE, LIVE_KICKOFF, 3, 8, True, 1.2, 50, 21, 4, 0, digest),
        MatchSide(
            LIVE_SEASON, LIVE_FIXTURE, LIVE_KICKOFF, 8, 3, False, 1.2, 50, 21, 4, None, digest
        ),
    )
    revised = _stats(
        con,
        LATER,
        {"shotFastbreak": 2, "expectedGoals": 2.3},
        {"shotFastbreak": 1, "attFastbreak": 2},
    )
    with pytest.raises(ValueError, match="incomplete"):
        _read(con, LATER)  # latest receipt not staged yet
    _rebuild(con, season=LIVE_SEASON, season_id=2026)
    assert _read(con) == before
    new = _read(con, LATER)
    assert [r.fastbreak_shots for r in new] == [2, None]
    assert new[0].xg == 2.3
    assert {r.payload_sha256 for r in new} == {revised}


def test_latest_official_version_is_final_and_season_specific(history):
    con, _ = history
    before = _read(con)
    con.execute(
        """INSERT INTO stg_live_fixture_version
           SELECT * REPLACE ('revision' AS capture_id, ? AS known_at, FALSE AS finished)
           FROM stg_live_fixture_version""",
        [LATER],
    )
    assert _read(con) == before
    assert _read(con, LATER) == ()
    assert load_matchup_facts(con, season="2025-26", cutoff=LATER) == ()


@pytest.mark.parametrize(
    "mutation",
    [
        "UPDATE stg_live_fixture_version SET team_a=1, team_h=4",
        "UPDATE stg_live_team_version SET team_code=NULL WHERE team_id=4",
        "UPDATE stg_live_fixture_version SET team_a_score=NULL",
        "UPDATE stg_live_fixture_version SET kickoff_time=NULL",
        "UPDATE stg_live_fixture_version SET team_h_score=-1",
        "UPDATE raw_pl_sdp_payload SET fetched_at=fetched_at - INTERVAL 1 DAY "
        "WHERE endpoint='match_stats'",
        "UPDATE raw_pl_sdp_payload SET sha256='bad' WHERE endpoint='match_stats'",
        "DELETE FROM raw_pl_sdp_payload",
    ],
)
def test_bad_or_partial_final_history_abstains(history, mutation):
    con, _ = history
    con.execute(mutation)
    with pytest.raises(ValueError, match="incomplete"):
        _read(con)


def test_missing_core_is_not_replaced_from_a_stale_version(history):
    con, _ = history
    _stats(con, LATER, {"expectedGoals": None}, {})
    _rebuild(con, season=LIVE_SEASON, season_id=2026)
    with pytest.raises(ValueError, match="incomplete"):
        _read(con, LATER)


def test_naive_cutoff_is_rejected(history):
    con, _ = history
    with pytest.raises(ValueError, match="timezone-aware"):
        _read(con, KNOWN.replace(tzinfo=None))
