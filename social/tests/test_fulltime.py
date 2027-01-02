"""Offline regression tests for post-match FULL-TIME FPL cards, roundup albums & scheduler."""

from __future__ import annotations

import io
from contextlib import closing
from datetime import UTC, datetime

from PIL import Image

from comet_social import fulltime, recap
from comet_social.config import Policy, Settings
from comet_social.delivery import Delivery
from comet_social.facebook import MAX_PHOTOS, MockPublisher
from comet_social.store import connect, migrate


def test_provisional_bonus_from_bps_follows_exact_fpl_tie_rules():
    # Standard 3-2-1
    assert fulltime.provisional_bonus_from_bps({1: 41, 2: 35, 3: 29, 4: 20}) == {
        1: 3,
        2: 2,
        3: 1,
    }
    # Tie for 1st (two players) -> both get +3, next gets +1, no +2
    assert fulltime.provisional_bonus_from_bps({1: 40, 2: 40, 3: 31, 4: 28}) == {
        1: 3,
        2: 3,
        3: 1,
    }
    # Tie for 1st (three players) -> all three get +3, no +2 or +1
    assert fulltime.provisional_bonus_from_bps({1: 38, 2: 38, 3: 38, 4: 35}) == {
        1: 3,
        2: 3,
        3: 3,
    }
    # Solo 1st, tie for 2nd -> 1st gets +3, tied 2nd get +2, no +1
    assert fulltime.provisional_bonus_from_bps({1: 41, 2: 32, 3: 32, 4: 27}) == {
        1: 3,
        2: 2,
        3: 2,
    }
    # Solo 1st, solo 2nd, tie for 3rd -> both tied 3rd get +1
    assert fulltime.provisional_bonus_from_bps({1: 41, 2: 35, 3: 28, 4: 28}) == {
        1: 3,
        2: 2,
        3: 1,
        4: 1,
    }


def _sample_postmatch_official(*, with_official_bonus: bool = False) -> dict:
    teams = [
        {"id": 1, "code": 36, "short_name": "BHA", "name": "Brighton"},
        {"id": 2, "code": 1, "short_name": "MUN", "name": "Man Utd"},
        {"id": 3, "code": 3, "short_name": "ARS", "name": "Arsenal"},
        {"id": 4, "code": 40, "short_name": "IPS", "name": "Ipswich Town"},
    ]
    bonus_184 = (
        [{"element": 201, "value": 3}, {"element": 101, "value": 2}, {"element": 202, "value": 1}]
        if with_official_bonus
        else []
    )
    fixtures = [
        {
            "id": 184,
            "event": 19,
            "kickoff_time": "2027-01-02T12:30:00Z",
            "finished": with_official_bonus,
            "finished_provisional": True,
            "team_h": 1,
            "team_a": 2,
            "team_h_score": 1,
            "team_a_score": 2,
            "stats": [
                {
                    "identifier": "goals_scored",
                    "h": [{"element": 101, "value": 1}],
                    "a": [{"element": 201, "value": 1}, {"element": 202, "value": 1}],
                },
                {
                    "identifier": "assists",
                    "h": [{"element": 102, "value": 1}],
                    "a": [{"element": 201, "value": 1}],
                },
                {
                    "identifier": "defensive_contribution",
                    "h": [{"element": 103, "value": 11}],
                    "a": [{"element": 203, "value": 12}],
                },
                {
                    "identifier": "saves",
                    "h": [{"element": 104, "value": 4}],
                    "a": [{"element": 204, "value": 3}],
                },
                {
                    "identifier": "bonus",
                    "h": [b for b in bonus_184 if b["element"] < 200],
                    "a": [b for b in bonus_184 if b["element"] >= 200],
                },
                {
                    "identifier": "bps",
                    "h": [
                        {"element": 101, "value": 34},
                        {"element": 102, "value": 22},
                        {"element": 103, "value": 20},
                        {"element": 104, "value": 16},
                    ],
                    "a": [
                        {"element": 201, "value": 45},
                        {"element": 202, "value": 31},
                        {"element": 203, "value": 25},
                        {"element": 204, "value": 18},
                    ],
                },
            ],
        },
        {
            "id": 181,
            "event": 19,
            "kickoff_time": "2027-01-02T15:00:00Z",
            "finished": False,
            "finished_provisional": True,
            "team_h": 3,
            "team_a": 4,
            "team_h_score": 2,
            "team_a_score": 0,
            "stats": [
                {"identifier": "goals_scored", "h": [{"element": 301, "value": 2}], "a": []},
                {
                    "identifier": "bps",
                    "h": [{"element": 301, "value": 48}, {"element": 302, "value": 29}],
                    "a": [{"element": 401, "value": 15}],
                },
            ],
        },
        {
            "id": 183,
            "event": 19,
            "kickoff_time": "2027-01-02T15:00:00Z",
            "finished": False,
            "finished_provisional": True,
            "team_h": 1,
            "team_a": 4,
            "team_h_score": 0,
            "team_a_score": 0,
            "stats": [
                {
                    "identifier": "bps",
                    "h": [{"element": 103, "value": 30}],
                    "a": [{"element": 401, "value": 27}],
                },
            ],
        },
    ]
    players = [
        {
            "id": 101,
            "code": 5001,
            "web_name": "Mitoma",
            "element_type": 3,
            "team": 1,
            "selected_by_percent": "18.4",
            "now_cost": 65,
        },
        {
            "id": 102,
            "code": 5002,
            "web_name": " Joao Pedro",
            "element_type": 4,
            "team": 1,
            "selected_by_percent": "21.0",
            "now_cost": 58,
        },
        {
            "id": 103,
            "code": 5003,
            "web_name": "Dunk",
            "element_type": 2,
            "team": 1,
            "selected_by_percent": "5.2",
            "now_cost": 45,
        },
        {
            "id": 104,
            "code": 5004,
            "web_name": "Verbruggen",
            "element_type": 1,
            "team": 1,
            "selected_by_percent": "6.0",
            "now_cost": 45,
        },
        {
            "id": 201,
            "code": 6001,
            "web_name": "B.Fernandes",
            "element_type": 3,
            "team": 2,
            "selected_by_percent": "41.2",
            "now_cost": 85,
        },
        {
            "id": 202,
            "code": 6002,
            "web_name": "Amad",
            "element_type": 3,
            "team": 2,
            "selected_by_percent": "19.5",
            "now_cost": 56,
        },
        {
            "id": 203,
            "code": 6003,
            "web_name": "Mazraoui",
            "element_type": 2,
            "team": 2,
            "selected_by_percent": "14.1",
            "now_cost": 47,
        },
        {
            "id": 204,
            "code": 6004,
            "web_name": "Onana",
            "element_type": 1,
            "team": 2,
            "selected_by_percent": "11.3",
            "now_cost": 50,
        },
        {
            "id": 301,
            "code": 7001,
            "web_name": "Saka",
            "element_type": 3,
            "team": 3,
            "selected_by_percent": "55.0",
            "now_cost": 105,
        },
        {
            "id": 302,
            "code": 7002,
            "web_name": "Gabriel",
            "element_type": 2,
            "team": 3,
            "selected_by_percent": "38.0",
            "now_cost": 62,
        },
        {
            "id": 401,
            "code": 8001,
            "web_name": "Delap",
            "element_type": 4,
            "team": 4,
            "selected_by_percent": "9.4",
            "now_cost": 57,
        },
    ]
    players[1]["web_name"] = "Joao Pedro"
    b201 = [{"identifier": "bonus", "value": 3, "points": 3}] if with_official_bonus else []
    b101 = [{"identifier": "bonus", "value": 2, "points": 2}] if with_official_bonus else []
    b202 = [{"identifier": "bonus", "value": 1, "points": 1}] if with_official_bonus else []
    event_live = {
        19: {
            "elements": [
                {
                    "id": 201,
                    "explain": [
                        {
                            "fixture": 184,
                            "stats": [
                                {"identifier": "minutes", "value": 90, "points": 2},
                                {"identifier": "goals_scored", "value": 1, "points": 5},
                                {"identifier": "assists", "value": 1, "points": 3},
                                *b201,
                            ],
                        }
                    ],
                },
                {
                    "id": 101,
                    "explain": [
                        {
                            "fixture": 184,
                            "stats": [
                                {"identifier": "minutes", "value": 90, "points": 2},
                                {"identifier": "goals_scored", "value": 1, "points": 5},
                                *b101,
                            ],
                        }
                    ],
                },
                {
                    "id": 202,
                    "explain": [
                        {
                            "fixture": 184,
                            "stats": [
                                {"identifier": "minutes", "value": 88, "points": 2},
                                {"identifier": "goals_scored", "value": 1, "points": 5},
                                *b202,
                            ],
                        }
                    ],
                },
                {
                    "id": 102,
                    "explain": [
                        {
                            "fixture": 184,
                            "stats": [
                                {"identifier": "minutes", "value": 90, "points": 2},
                                {"identifier": "assists", "value": 1, "points": 3},
                            ],
                        }
                    ],
                },
                {
                    "id": 103,
                    "explain": [
                        {
                            "fixture": 184,
                            "stats": [
                                {"identifier": "minutes", "value": 90, "points": 2},
                                {"identifier": "defensive_contribution", "value": 11, "points": 2},
                            ],
                        },
                        {
                            "fixture": 183,
                            "stats": [
                                {"identifier": "minutes", "value": 90, "points": 2},
                                {"identifier": "clean_sheets", "value": 1, "points": 4},
                            ],
                        },
                    ],
                },
                {
                    "id": 104,
                    "explain": [
                        {
                            "fixture": 184,
                            "stats": [
                                {"identifier": "minutes", "value": 90, "points": 2},
                                {"identifier": "saves", "value": 4, "points": 1},
                            ],
                        }
                    ],
                },
                {
                    "id": 203,
                    "explain": [
                        {
                            "fixture": 184,
                            "stats": [
                                {"identifier": "minutes", "value": 90, "points": 2},
                                {"identifier": "defensive_contribution", "value": 12, "points": 2},
                            ],
                        }
                    ],
                },
                {
                    "id": 204,
                    "explain": [
                        {
                            "fixture": 184,
                            "stats": [
                                {"identifier": "minutes", "value": 90, "points": 2},
                                {"identifier": "saves", "value": 3, "points": 1},
                            ],
                        }
                    ],
                },
                {
                    "id": 301,
                    "explain": [
                        {
                            "fixture": 181,
                            "stats": [
                                {"identifier": "minutes", "value": 90, "points": 2},
                                {"identifier": "goals_scored", "value": 2, "points": 10},
                                {"identifier": "clean_sheets", "value": 1, "points": 1},
                            ],
                        }
                    ],
                },
                {
                    "id": 302,
                    "explain": [
                        {
                            "fixture": 181,
                            "stats": [
                                {"identifier": "minutes", "value": 90, "points": 2},
                                {"identifier": "clean_sheets", "value": 1, "points": 4},
                            ],
                        }
                    ],
                },
                {
                    "id": 401,
                    "explain": [
                        {
                            "fixture": 181,
                            "stats": [{"identifier": "minutes", "value": 90, "points": 2}],
                        },
                        {
                            "fixture": 183,
                            "stats": [{"identifier": "minutes", "value": 90, "points": 2}],
                        },
                    ],
                },
            ]
        }
    }
    return {
        "season": "2026-27",
        "captured_at": "2027-01-02T14:30:00Z",
        "events": [{"id": 19, "finished": False, "data_checked": False}],
        "teams": teams,
        "players": players,
        "fixtures": fixtures,
        "event_live": event_live,
    }


def test_build_and_render_single_and_multi_match_fulltime_slots():
    off_prov = _sample_postmatch_official(with_official_bonus=False)
    m184 = fulltime.build_fulltime_match(off_prov, 184)
    assert not m184["bonus_is_official"]
    # Provisional BPS bonus (+3 B.Fernandes=13, +2 Mitoma=9, +1 Amad=8) matches official points!
    assert [(p["name"], p["pts"], p["bonus"]) for p in m184["podium"]] == [
        ("B.Fernandes", 13, 3),
        ("Mitoma", 9, 2),
        ("Amad", 8, 1),
    ]
    assert [p["name"] for p in m184["home_others"]] == ["Joao Pedro", "Dunk", "Verbruggen"]
    assert [p["name"] for p in m184["away_others"]] == ["Mazraoui", "Onana"]

    off_final = _sample_postmatch_official(with_official_bonus=True)
    m184_final = fulltime.build_fulltime_match(off_final, 184)
    assert m184_final["bonus_is_official"]
    assert [(p["name"], p["pts"]) for p in m184_final["podium"]] == [
        ("B.Fernandes", 13),
        ("Mitoma", 9),
        ("Amad", 8),
    ]

    # Single-match media = 1 image (1080x1350)
    slot_single = fulltime.build_fulltime_slot(off_prov, [184])
    imgs1, alts1 = fulltime.render_fulltime_slot_media(slot_single)
    assert len(imgs1) == len(alts1) == 1
    with Image.open(io.BytesIO(imgs1[0])) as im:
        assert im.size == (1080, 1350)
    cap1 = fulltime.compose_fulltime_caption(slot_single)
    assert "Brighton 1 - 2 Man Utd" in cap1
    assert "รวมโบนัส +3/+2/+1 เบื้องต้นคำนวณจาก BPS" in cap1

    # Multi-match slot = 1 cover + N detail cards (all 1080x1350), capped at MAX_PHOTOS
    slot_multi = fulltime.build_fulltime_slot(off_prov, [181, 183])
    imgs_m, alts_m = fulltime.render_fulltime_slot_media(slot_multi)
    assert len(imgs_m) == len(alts_m) == 3
    for blob in imgs_m:
        with Image.open(io.BytesIO(blob)) as im:
            assert im.size == (1080, 1350)
    cap_m = fulltime.compose_fulltime_caption(slot_multi)
    assert "จบเกมครบทั้ง 2 คู่" in cap_m

    # 10-match GW38-style simultaneous slot stays within MAX_PHOTOS (10)
    ten_matches = {**slot_multi, "matches": [slot_multi["matches"][0]] * 10}
    imgs_10, alts_10 = fulltime.render_fulltime_slot_media(ten_matches)
    assert len(imgs_10) == len(alts_10) == MAX_PHOTOS


def test_scheduled_fulltime_waits_for_entire_slot_and_deduplicates(tmp_path):
    migrate(tmp_path)
    cfg = Settings(
        directory=tmp_path,
        page="1450467878160663",
        policy=Policy(mode="FULL_AUTO", gap=45, max_per_day=10),
        enabled=True,
        stop=False,
    )
    pub = MockPublisher("1450467878160663")

    # 1) 14:48 UTC (21:48 ICT): 138 min after 12:30Z kickoff -> fixture 184 fires as 1-photo post!
    # Meanwhile 15:00Z slot hasn't kicked off / finished yet.
    t_1448 = datetime(2027, 1, 2, 14, 48, tzinfo=UTC)
    off = _sample_postmatch_official(with_official_bonus=False)
    off["captured_at"] = "2027-01-02T14:45:00Z"
    off["fixtures"][1]["finished_provisional"] = False
    off["fixtures"][2]["finished_provisional"] = False

    with closing(connect(tmp_path)) as db:
        svc = Delivery(db, cfg, clock=lambda: t_1448)
        sent1 = recap.run_scheduled_recaps(db, svc, off, pub, t_1448)
        assert sent1 == ["facebook:1450467878160663:fulltime:2026-27:19:20270102T1230Z"]
        assert len(list(pub.posts.values())[0]["photo_ids"]) == 1

    # 2) 16:55 UTC: only 1 of 2 matches in 15:00Z slot is finished_provisional -> waits for entire slot!
    t_1655 = datetime(2027, 1, 2, 16, 55, tzinfo=UTC)
    off2 = _sample_postmatch_official(with_official_bonus=False)
    off2["captured_at"] = "2027-01-02T16:52:00Z"
    off2["fixtures"][1]["finished_provisional"] = True
    off2["fixtures"][2]["finished_provisional"] = False
    with closing(connect(tmp_path)) as db:
        svc = Delivery(db, cfg, clock=lambda: t_1655)
        assert recap.run_scheduled_recaps(db, svc, off2, pub, t_1655) == []

    # 3) 17:18 UTC: both 15:00Z matches finished_provisional -> publishes 3-photo album once!
    t_1718 = datetime(2027, 1, 2, 17, 18, tzinfo=UTC)
    off3 = _sample_postmatch_official(with_official_bonus=False)
    off3["captured_at"] = "2027-01-02T17:15:00Z"
    with closing(connect(tmp_path)) as db:
        svc = Delivery(db, cfg, clock=lambda: t_1718)
        sent3 = recap.run_scheduled_recaps(db, svc, off3, pub, t_1718)
        assert sent3 == ["facebook:1450467878160663:fulltime:2026-27:19:20270102T1500Z"]
        assert len(pub.posts) == 2
        latest_post = list(pub.posts.values())[-1]
        assert len(latest_post["photo_ids"]) == 3
        # Re-tick does not double-send
        assert recap.run_scheduled_recaps(db, svc, off3, pub, t_1718) == []
