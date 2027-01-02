"""Offline regression tests for Dream XI and Matchday Popular Haulers graphics."""

from __future__ import annotations

import io
from contextlib import closing
from datetime import UTC, datetime

import pytest
from PIL import Image

from comet_social import recap
from comet_social.config import Policy, Settings
from comet_social.delivery import Delivery
from comet_social.facebook import MockPublisher
from comet_social.store import connect, migrate


def _sample_official(*, finished: bool = True, data_checked: bool = True) -> dict:
    teams = [
        {"id": 1, "code": 8, "short_name": "CHE", "name": "Chelsea"},
        {"id": 2, "code": 14, "short_name": "LIV", "name": "Liverpool"},
        {"id": 3, "code": 43, "short_name": "MCI", "name": "Man City"},
        {"id": 4, "code": 2, "short_name": "LEE", "name": "Leeds"},
    ]
    fixtures = [
        {
            "id": 101,
            "event": 18,
            "kickoff_time": "2026-12-29T19:30:00Z",
            "finished": finished,
            "finished_provisional": True,
            "team_h": 3,
            "team_a": 4,
            "team_h_score": 0,
            "team_a_score": 0,
            "stats": [
                {"identifier": "saves", "h": [{"element": 1, "value": 4}], "a": []},
                {
                    "identifier": "bonus",
                    "h": [{"element": 1, "value": 3}, {"element": 2, "value": 2}],
                    "a": [{"element": 3, "value": 1}],
                },
                {
                    "identifier": "bps",
                    "h": [{"element": 1, "value": 35}, {"element": 2, "value": 30}],
                    "a": [{"element": 3, "value": 28}],
                },
            ],
        },
        {
            "id": 102,
            "event": 18,
            "kickoff_time": "2026-12-30T20:15:00Z",
            "finished": finished,
            "finished_provisional": True,
            "team_h": 1,
            "team_a": 2,
            "team_h_score": 3,
            "team_a_score": 2,
            "stats": [
                {
                    "identifier": "goals_scored",
                    "h": [{"element": 6, "value": 2}, {"element": 11, "value": 1}],
                    "a": [{"element": 7, "value": 2}],
                },
                {
                    "identifier": "assists",
                    "h": [{"element": 6, "value": 1}],
                    "a": [{"element": 8, "value": 2}],
                },
                {
                    "identifier": "bonus",
                    "h": [{"element": 6, "value": 3}, {"element": 11, "value": 1}],
                    "a": [{"element": 7, "value": 2}],
                },
                {
                    "identifier": "bps",
                    "h": [{"element": 6, "value": 58}, {"element": 11, "value": 34}],
                    "a": [{"element": 7, "value": 50}, {"element": 8, "value": 40}],
                },
            ],
        },
    ]
    players = [
        # GK (2)
        {
            "id": 1,
            "code": 1001,
            "web_name": "Rulli",
            "element_type": 1,
            "team": 3,
            "event_points": 10,
            "selected_by_percent": "0.5",
            "now_cost": 45,
        },
        {
            "id": 12,
            "code": 1012,
            "web_name": "Sanchez",
            "element_type": 1,
            "team": 1,
            "event_points": 2,
            "selected_by_percent": "8.0",
            "now_cost": 48,
        },
        # DEF (5)
        {
            "id": 2,
            "code": 1002,
            "web_name": "Guehi",
            "element_type": 2,
            "team": 3,
            "event_points": 9,
            "selected_by_percent": "12.0",
            "now_cost": 46,
        },
        {
            "id": 3,
            "code": 1003,
            "web_name": "Justin",
            "element_type": 2,
            "team": 4,
            "event_points": 7,
            "selected_by_percent": "3.5",
            "now_cost": 45,
        },
        {
            "id": 4,
            "code": 1004,
            "web_name": "Gusto",
            "element_type": 2,
            "team": 1,
            "event_points": 6,
            "selected_by_percent": "9.5",
            "now_cost": 50,
        },
        {
            "id": 5,
            "code": 1005,
            "web_name": "Konate",
            "element_type": 2,
            "team": 2,
            "event_points": 5,
            "selected_by_percent": "14.0",
            "now_cost": 55,
        },
        {
            "id": 13,
            "code": 1013,
            "web_name": "Struijk",
            "element_type": 2,
            "team": 4,
            "event_points": 6,
            "selected_by_percent": "1.2",
            "now_cost": 44,
        },
        # MID (5)
        {
            "id": 6,
            "code": 244850,
            "web_name": "Rogers",
            "element_type": 3,
            "team": 1,
            "event_points": 17,
            "selected_by_percent": "44.1",
            "now_cost": 58,
        },
        {
            "id": 7,
            "code": 494595,
            "web_name": "Wirtz",
            "element_type": 3,
            "team": 2,
            "event_points": 15,
            "selected_by_percent": "35.9",
            "now_cost": 85,
        },
        {
            "id": 8,
            "code": 424876,
            "web_name": "Szoboszlai",
            "element_type": 3,
            "team": 2,
            "event_points": 11,
            "selected_by_percent": "16.6",
            "now_cost": 65,
        },
        {
            "id": 9,
            "code": 1009,
            "web_name": "Caicedo",
            "element_type": 3,
            "team": 1,
            "event_points": 10,
            "selected_by_percent": "1.5",
            "now_cost": 50,
        },
        {
            "id": 10,
            "code": 1010,
            "web_name": "Foden",
            "element_type": 3,
            "team": 3,
            "event_points": 3,
            "selected_by_percent": "20.0",
            "now_cost": 90,
        },
        # FWD (3)
        {
            "id": 11,
            "code": 1011,
            "web_name": "Jackson",
            "element_type": 4,
            "team": 1,
            "event_points": 10,
            "selected_by_percent": "18.2",
            "now_cost": 78,
        },
        {
            "id": 14,
            "code": 1014,
            "web_name": "Haaland",
            "element_type": 4,
            "team": 3,
            "event_points": 2,
            "selected_by_percent": "62.0",
            "now_cost": 150,
        },
        {
            "id": 15,
            "code": 1015,
            "web_name": "Nunez",
            "element_type": 4,
            "team": 2,
            "event_points": 4,
            "selected_by_percent": "7.0",
            "now_cost": 72,
        },
    ]
    return {
        "season": "2026-27",
        "captured_at": "2026-12-31T02:18:00Z",
        "events": [
            {
                "id": 18,
                "finished": finished,
                "data_checked": data_checked,
                "average_entry_score": 54,
                "highest_score": 139,
            }
        ],
        "teams": teams,
        "fixtures": fixtures,
        "players": players,
    }


def test_football_night_groups_early_morning_bangkok_kickoffs():
    assert recap.football_night_bkk("2026-12-30T19:30:00Z").isoformat() == "2026-12-30"
    assert recap.football_night_bkk("2026-12-30T20:15:00Z").isoformat() == "2026-12-30"
    assert recap.football_night_bkk("2026-12-30T12:30:00Z").isoformat() == "2026-12-30"


def test_dream_xi_and_haulers_render_deterministic_pngs():
    official = _sample_official()
    xi = recap.build_dream_xi(official, gw=18)
    assert len(xi["players"]) == 11
    assert xi["formation"] == "4-4-2" or xi["formation"] in {
        "3-4-3",
        "3-5-2",
        "4-4-2",
        "4-3-3",
        "4-5-1",
        "5-3-2",
        "5-4-1",
        "5-2-3",
    }
    assert xi["top_points"] == 17
    png_xi = recap.render_dream_xi(xi)
    assert png_xi == recap.render_dream_xi(xi)
    with Image.open(io.BytesIO(png_xi)) as im:
        assert im.size == (1080, 1350) and im.mode == "RGB"
    cap_xi = recap.compose_dream_xi_caption(xi)
    assert "ขอแสดงความยินดี" in cap_xi and "Rogers (CHE) : 17 คะแนน" in cap_xi

    haul = recap.build_matchday_haulers(official, gw=18, night_bkk="2026-12-30")
    # Caicedo (1.5% owned) must NOT appear in popular haulers; Rogers, Wirtz, Szoboszlai, Jackson must!
    names = [p["name"] for p in haul["players"]]
    assert names == ["Rogers", "Wirtz", "Szoboszlai", "Jackson"]
    png_haul = recap.render_haulers(haul)
    with Image.open(io.BytesIO(png_haul)) as im:
        assert im.size == (1080, 1350) and im.mode == "RGB"
    cap_haul = recap.compose_haulers_caption(haul)
    assert "ตัวแบกขวัญใจมหาชน" in cap_haul and "Caicedo" not in cap_haul


def test_quiet_match_night_returns_empty_and_refuses_blank_render():
    official = _sample_official()
    # Night 2026-12-29 had only Guehi (9 pts, 12%) and Rulli (10 pts, 0.5%) -> 0 popular >=10pt haulers
    haul = recap.build_matchday_haulers(official, gw=18, night_bkk="2026-12-29")
    assert haul["players"] == []
    with pytest.raises(recap.LayoutError):
        recap.render_haulers(haul)


def test_double_gameweek_uses_event_live_per_fixture_points():
    official = _sample_official()
    # Give Chelsea (team 1) a second completed fixture in GW18 on 2026-12-29
    official["fixtures"].append(
        {
            "id": 100,
            "event": 18,
            "kickoff_time": "2026-12-29T19:30:00Z",
            "finished": True,
            "finished_provisional": True,
            "team_h": 1,
            "team_a": 4,
            "team_h_score": 2,
            "team_a_score": 0,
            "stats": [{"identifier": "bonus", "h": [{"element": 6, "value": 3}], "a": []}],
        }
    )
    # Without event_live, DGW must fail closed rather than misattributing cumulative points
    with pytest.raises(ValueError, match="Double Gameweek"):
        recap.build_matchday_haulers(official, gw=18, night_bkk="2026-12-30")

    # Suppose Rogers scored 15 pts on Dec 29 (fixture 100) and only 2 pts on Dec 30 (fixture 102)
    official["event_live"] = {
        18: {
            "elements": [
                {
                    "id": 6,
                    "explain": [
                        {
                            "fixture": 100,
                            "stats": [{"identifier": "goals_scored", "value": 2, "points": 15}],
                        },
                        {
                            "fixture": 102,
                            "stats": [{"identifier": "minutes", "value": 90, "points": 2}],
                        },
                    ],
                },
                {
                    "id": 7,
                    "explain": [
                        {
                            "fixture": 102,
                            "stats": [{"identifier": "goals_scored", "value": 2, "points": 15}],
                        }
                    ],
                },
            ]
        }
    }
    dec30 = recap.build_matchday_haulers(official, gw=18, night_bkk="2026-12-30")
    assert [p["name"] for p in dec30["players"]] == ["Wirtz"]
    dec29 = recap.build_matchday_haulers(official, gw=18, night_bkk="2026-12-29")
    assert [p["name"] for p in dec29["players"]] == ["Rogers"]


def test_scheduled_recaps_fire_at_0800_and_1200_bkk_once_each(tmp_path):
    migrate(tmp_path)
    cfg = Settings(
        directory=tmp_path,
        page="1450467878160663",
        policy=Policy(mode="FULL_AUTO", gap=60),
        enabled=True,
        stop=False,
    )
    pub = MockPublisher("1450467878160663")

    # 1) 08:15 ICT (01:15 UTC on Dec 31), data_checked still False -> fires TOP HAULS only!
    t_0815 = datetime(2026, 12, 31, 1, 15, tzinfo=UTC)
    off_morning = _sample_official(finished=False, data_checked=False)
    off_morning["captured_at"] = "2026-12-31T01:05:00Z"
    with closing(connect(tmp_path)) as db:
        svc = Delivery(db, cfg, clock=lambda: t_0815)
        sent1 = recap.run_scheduled_recaps(db, svc, off_morning, pub, t_0815)
        assert sent1 == ["facebook:1450467878160663:haulers:2026-27:18:2026-12-30"]
        # Immediate re-tick does NOT double-send
        assert recap.run_scheduled_recaps(db, svc, off_morning, pub, t_0815) == []

    # 2) 12:10 ICT (05:10 UTC), data_checked still False -> waits for official finality!
    t_1210 = datetime(2026, 12, 31, 5, 10, tzinfo=UTC)
    off_noon_unchecked = _sample_official(finished=False, data_checked=False)
    off_noon_unchecked["captured_at"] = "2026-12-31T05:00:00Z"
    with closing(connect(tmp_path)) as db:
        svc = Delivery(db, cfg, clock=lambda: t_1210)
        assert recap.run_scheduled_recaps(db, svc, off_noon_unchecked, pub, t_1210) == []

    # 3) 12:20 ICT (05:20 UTC), data_checked flips True -> fires DREAM XI once!
    t_1220 = datetime(2026, 12, 31, 5, 20, tzinfo=UTC)
    off_noon_checked = _sample_official(finished=True, data_checked=True)
    off_noon_checked["captured_at"] = "2026-12-31T05:18:00Z"
    with closing(connect(tmp_path)) as db:
        svc = Delivery(db, cfg, clock=lambda: t_1220)
        sent3 = recap.run_scheduled_recaps(db, svc, off_noon_checked, pub, t_1220)
        assert sent3 == ["facebook:1450467878160663:dream_xi:2026-27:18"]
        assert recap.run_scheduled_recaps(db, svc, off_noon_checked, pub, t_1220) == []


def test_recap_prefers_front_portrait_over_duel_portrait(tmp_path):
    from comet_social import assets

    reg = tmp_path / "assets" / "registry.json"

    def make_png(rgb: tuple[int, int, int]) -> bytes:
        im = Image.new("RGBA", (64, 64), (*rgb, 255))
        buf = io.BytesIO()
        im.save(buf, "PNG")
        return buf.getvalue()

    assets.register(
        reg,
        make_png((20, 40, 220)),
        kind="portrait",
        season="2026-27",
        team_code=8,
        player_code=244850,
        name="Rogers",
        position="MID",
        pose="duel",
        facing="right",
        source="duel-test",
        rights="test",
        verified=True,
    )
    assets.register(
        reg,
        make_png((220, 180, 30)),
        kind="portrait",
        season="2026-27",
        team_code=8,
        player_code=244850,
        name="Rogers",
        position="MID",
        pose="front",
        facing="front",
        source="front-test",
        rights="test",
        verified=True,
    )
    sprite, kind = recap._resolve_player_sprite(
        reg, "2026-27", {"code": 244850, "pos": "MID", "team_code": 8}, 120, 120
    )
    assert kind == "portrait"
    r, g, b, _ = sprite.getpixel((sprite.width // 2, sprite.height // 2))
    assert (r, g, b) == (220, 180, 30)


def _sample_schedule_match(
    fid: int,
    kickoff_utc: str,
    home_code: int,
    home_short: str,
    home_name: str,
    away_code: int,
    away_short: str,
    away_name: str,
    *,
    gw: int = 19,
) -> dict:
    return {
        "season": "2026-27",
        "fixture": fid,
        "gw": gw,
        "kickoff_time": kickoff_utc,
        "status": "scheduled",
        "updated_at": "2027-01-02T07:53:00Z",
        "as_of": "2027-01-01T18:00:00Z",
        "blocks": [],
        "warnings": [],
        "home": {
            "team_code": home_code,
            "short_name": home_short,
            "name": home_name,
            "candidates": [],
            "players": [],
        },
        "away": {
            "team_code": away_code,
            "short_name": away_short,
            "name": away_name,
            "candidates": [],
            "players": [],
        },
    }


def test_daily_schedule_render_and_caption_supports_cross_midnight_and_10_match_slate():
    matches = [
        _sample_schedule_match(
            184, "2027-01-02T12:30:00Z", 36, "BHA", "Brighton", 1, "MUN", "Man Utd"
        ),
        _sample_schedule_match(
            181, "2027-01-02T15:00:00Z", 3, "ARS", "Arsenal", 40, "IPS", "Ipswich Town"
        ),
        _sample_schedule_match(
            182, "2027-01-02T17:30:00Z", 91, "BOU", "Bournemouth", 7, "AVL", "Aston Villa"
        ),
    ]
    png = recap.render_daily_schedule(matches)
    with Image.open(io.BytesIO(png)) as im:
        assert im.format == "PNG"
        assert im.size == (1080, 1350)
    cap = recap.compose_daily_schedule_caption(matches)
    assert "วันเสาร์ที่ 2 ม.ค. ต่อคืนเช้ามืดวันที่ 3 ม.ค. 2027 ตามเวลาไทย" in cap
    assert "⏰ เวลา 19:30 น." in cap
    assert "⏰ เวลา 22:00 น." in cap
    assert "⏰ เวลา 00:30 น. (เช้ามืดวันที่ 3 ม.ค.)" in cap
    assert "• Bournemouth พบ Aston Villa" in cap
    alt = recap.compose_daily_schedule_alt(matches)
    assert "GW19 (3 คู่)" in alt

    # Full 10-fixture GW38-style slate must also render cleanly without LayoutError
    ten = [
        _sample_schedule_match(
            370 + i,
            "2027-05-23T15:00:00Z",
            3,
            "ARS",
            "Arsenal",
            14,
            "LIV",
            "Liverpool",
            gw=38,
        )
        for i in range(1, 11)
    ]
    png10 = recap.render_daily_schedule(ten)
    with Image.open(io.BytesIO(png10)) as im10:
        assert im10.size == (1080, 1350)


def test_daily_schedule_fires_in_safe_prime_window_and_skips_single_or_late_ticks(tmp_path):
    migrate(tmp_path)
    cfg = Settings(
        directory=tmp_path,
        page="1450467878160663",
        policy=Policy(mode="FULL_AUTO", publish=120, gap=60, max_per_day=7),
        enabled=True,
        stop=False,
    )
    pub = MockPublisher("1450467878160663")

    matches = [
        _sample_schedule_match(
            184, "2027-01-02T12:30:00Z", 36, "BHA", "Brighton", 1, "MUN", "Man Utd"
        ),
        _sample_schedule_match(
            181, "2027-01-02T15:00:00Z", 3, "ARS", "Arsenal", 40, "IPS", "Ipswich Town"
        ),
        _sample_schedule_match(
            182, "2027-01-02T17:30:00Z", 91, "BOU", "Bournemouth", 7, "AVL", "Aston Villa"
        ),
    ]
    official = {
        "season": "2026-27",
        "captured_at": "2027-01-02T07:10:00Z",
        "events": [],
        "teams": [],
        "elements": [],
        "fixtures": [
            {"id": 184, "event": 19, "kickoff_time": "2027-01-02T12:30:00Z", "finished": False},
            {"id": 181, "event": 19, "kickoff_time": "2027-01-02T15:00:00Z", "finished": False},
            {"id": 182, "event": 19, "kickoff_time": "2027-01-02T17:30:00Z", "finished": False},
        ],
    }

    # 1) Single-fixture night is skipped (no duplicate of the 1-match poster)
    t_1518 = datetime(2027, 1, 2, 8, 18, tzinfo=UTC)  # 15:18 ICT
    official_single = {
        **official,
        "captured_at": "2027-01-02T08:15:00Z",
        "fixtures": [official["fixtures"][0]],
    }
    with closing(connect(tmp_path)) as db:
        svc = Delivery(db, cfg, clock=lambda: t_1518)
        assert (
            recap.run_scheduled_recaps(db, svc, official_single, pub, t_1518, matches=[matches[0]])
            == []
        )

    # 2) Too early (14:15 ICT = 07:15 UTC, before 14:50 ICT window for 19:30 kickoff) -> waits
    t_1415 = datetime(2027, 1, 2, 7, 15, tzinfo=UTC)
    with closing(connect(tmp_path)) as db:
        svc = Delivery(db, cfg, clock=lambda: t_1415)
        assert recap.run_scheduled_recaps(db, svc, official, pub, t_1415, matches=matches) == []

    # 3) Too close to prematch due (17:00 ICT = 10:00 UTC, inside 70-min safety buffer before 17:30 ICT due) -> skipped
    t_1700 = datetime(2027, 1, 2, 10, 0, tzinfo=UTC)
    off_1700 = {**official, "captured_at": "2027-01-02T09:50:00Z"}
    with closing(connect(tmp_path)) as db:
        svc = Delivery(db, cfg, clock=lambda: t_1700)
        assert recap.run_scheduled_recaps(db, svc, off_1700, pub, t_1700, matches=matches) == []

    # 4) Inside 14:50..16:20 ICT prime window (15:18 ICT = 08:18 UTC) -> fires once!
    off_1518 = {**official, "captured_at": "2027-01-02T08:15:00Z"}
    with closing(connect(tmp_path)) as db:
        svc = Delivery(db, cfg, clock=lambda: t_1518)
        sent = recap.run_scheduled_recaps(db, svc, off_1518, pub, t_1518, matches=matches)
        assert sent == ["facebook:1450467878160663:daily_schedule:2026-27:19:2027-01-02"]
        # Re-tick does NOT double-send
        assert recap.run_scheduled_recaps(db, svc, off_1518, pub, t_1518, matches=matches) == []
