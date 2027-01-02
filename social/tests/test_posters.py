"""Poster-specific text, art direction, sample isolation and calendar coverage."""

import io
from copy import deepcopy
from unittest.mock import patch

import pytest
from PIL import Image

from comet_social import assets, demo, poster, render


@pytest.fixture
def derby():
    return next(m for m in demo.sample() if m["fixture"] == 168)


@pytest.fixture
def text(monkeypatch):
    labels = []
    draw = render.Card.text

    def capture(self, value, *args, **kwargs):
        labels.append(value)
        return draw(self, value, *args, **kwargs)

    monkeypatch.setattr(render.Card, "text", capture)
    return labels


def test_feed_uses_recent_results_then_averages_and_bangkok_kickoff(derby, text):
    img = render.render([derby], layout="poster", demo=True)
    assert len(img) < 9_900_000
    assert "เฉลี่ยต่อเกม • 5 นัดหลังในลีก" in text
    assert {"2.34", "1.73", "1.78", "1.56"} <= set(text)
    assert text.count("xG") == text.count("xGC") == 2
    assert [s for s in text if s in ("W", "D", "L")] == list("LLWLLWDDDW")
    assert text.index("ฟอร์ม 5 นัด") < text.index("เก่า → ใหม่") < text.index("xG")
    assert any("23:30 น. เวลาไทย" in s for s in text)
    assert not any("xP" in s or "รู้หรือไม่" in s or "คาดการณ์" in s for s in text)
    assert any("ตัวอย่างย้อนหลัง" in s for s in text)
    # New projections cannot silently turn the two averages into predictions.
    derby["home"].update(goals=6, cs=0.3)
    derby["insights"] = []
    assert render.render([derby], layout="poster", demo=True) == img


def test_partial_comparison_and_unverified_fact_both_omitted(derby, text):
    derby["away"]["form"]["xg_n"] = 3
    derby["insights"] = [{"text": "ยังไม่มีหลักฐาน"}]
    render.render([derby], layout="poster", demo=True, size=(1080, 1920))
    assert "รู้หรือไม่?" not in text and "ยังไม่มีหลักฐาน" not in text
    assert "xG" not in text and "xGC" not in text and "0.00" not in text
    assert [s for s in text if s in ("W", "D", "L")] == list("LLWLLWDDDW")
    assert {"MAN UTD", "NOTT'M FOREST"} <= set(text)


def test_only_one_verified_story_fact(derby, text):
    assert derby["insights"]
    render.render([derby], layout="poster", demo=True, size=(1080, 1920))
    assert text.count("รู้หรือไม่?") == 1
    assert [i["text"] for i in derby["insights"] if i["text"] in text] == [
        derby["insights"][0]["text"]
    ]


@pytest.mark.parametrize("height", [1080, 1350, 1920])
def test_fixture_ribbon_clears_wordmark_and_both_portraits(derby, height):
    with (
        patch.object(poster, "_brand", wraps=poster._brand) as brand,
        patch.object(poster, "_banner", wraps=poster._banner) as ribbon,
        patch.object(poster, "_hero", wraps=poster._hero) as hero,
    ):
        render.render([derby], layout="poster", demo=True, size=(1080, height))
    ribbon.assert_called_once()
    _, label, y = ribbon.call_args.args[:3]
    assert "27 ธ.ค. 2026" in label and "23:30 น. เวลาไทย" in label
    assert brand.call_args.args[2] < y - 31
    assert hero.call_count == 2
    assert all(call.args[3] > y + 31 for call in hero.call_args_list)


@pytest.mark.parametrize("size", [(1080, 1080), (1080, 1350), (1080, 1920)])
def test_bottom_overlay_and_short_form_on_each_format(derby, size, text):
    team = derby["home"]
    team["history"] = team["history"][-2:]
    team["history"][0]["provisional"] = True
    team["form"] = dict(
        played=2,
        results=["L", "L"],
        provisional=1,
        fixtures=[r["fixture"] for r in team["history"]],
    )
    image = render.render([derby], layout="poster", demo=True, size=size)
    assert [s for s in text if s in ("W", "D", "L")] == list("LLWDDDW")
    assert "xG" not in text and "xGC" not in text
    assert not any("รวมผลเบื้องต้น" in s for s in text)
    with Image.open(io.BytesIO(image)) as im:
        assert im.size == size
        # The stadium texture continues all the way down behind the lower text.
        strip = im.crop((0, size[1] - 245, 28, size[1] - 85))
        assert strip.getcolors(maxcolors=20) is None


def test_missing_results_do_not_disguise_the_other_side_or_hide_averages(derby, text):
    derby["away"]["form"].pop("results")
    render.render([derby], layout="poster", demo=True, size=(1080, 1080))
    assert [s for s in text if s in ("W", "D", "L")] == list("LLWLL")
    assert "—" in text and text.count("xG") == 2
    derby["home"]["form"]["results"][1:3] = ["W", "L"]
    with pytest.raises(ValueError, match="scores"):
        render.render([derby], layout="poster", demo=True)


def test_clash_uses_alternate_visitor_tint_without_changing_kit(derby):
    original = deepcopy(derby)
    assert poster.colours(derby) == (poster.CLUBS["1"][0], poster.CLUBS["17"][1])
    assert derby == original
    blue = next(m for m in demo.sample() if m["fixture"] == 164)
    assert poster.colours(blue) == (poster.CLUBS["11"][0], poster.CLUBS["56"][0])


def test_inward_duels_and_manual_priority_without_leaking_demo_art(derby):
    card = render.Card(1350, "classic", None, True)
    live = render.Card(1350, "classic", None, False)
    for key, facing in (("home", "right"), ("away", "left")):
        art = poster.featured(card, derby, key)
        assert art["pose"] == "duel" and art["facing"] == facing
        assert art["team_code"] == derby[key]["team_code"]
        assert not poster.featured(live, derby, key)
    team = derby["away"]
    missing = next(p for p in team["players"] if p["code"] != art["player_code"])
    team["poster_player_code"] = missing["code"]
    assert poster.featured(card, derby, "away") is None
    team["poster_player_code"] = -1
    with pytest.raises(render.LayoutError, match="Pinned"):
        render.render([derby], layout="poster", demo=True)


def test_club_only_art_and_neutral_fallback(tmp_path, derby, text):
    registry = tmp_path / "registry.json"
    icon = io.BytesIO()
    Image.new("RGB", (64, 64), "#11ee32").save(icon, "PNG")
    assets.register(
        registry,
        icon.getvalue(),
        kind="badge",
        season=derby["season"],
        team_code=1,
        verified=True,
        source="synthetic",
        rights="test",
    )
    raw = render.render([derby], layout="poster", registry=registry)
    with Image.open(io.BytesIO(raw)) as png:
        assert png.getpixel((270, 662)) == (17, 238, 50)
    assert "NFO" in text and "MUN" not in text
    assert not any("ตัวอย่างย้อนหลัง" in s for s in text)
    derby["home"]["players"][0]["team_code"] = 17
    with pytest.raises(render.LayoutError, match="membership"):
        render.render([derby], layout="poster", registry=registry)


@pytest.mark.parametrize("count", [2, 3, 4, 5, 9])
def test_square_album_cover_has_every_fixture_even_if_feed_hides_a_tile(count, text):
    rows = demo.sample()[:count]
    for row in rows:
        row["kickoff_time"] = "2026-12-26T15:00:00Z"
    raw = render.render(rows, layout="poster", size=(1080, 1080), demo=True)
    assert sum("22:00" in s for s in text) == 1
    assert f"{count} คู่เตะพร้อมกัน • ส. 26 ธ.ค. 2026 • 22:00 น. เวลาไทย" in text
    assert all(m[key]["name"].upper() in text for key in ("home", "away") for m in rows)
    assert "xG" not in text and text.count("VS") == count
    assert render.render(rows[::-1], layout="poster", size=(1080, 1080), demo=True) == raw


def test_midnight_rollover_and_album_limit(text):
    rows = demo.sample()
    for i, m in enumerate(rows):
        m["kickoff_time"] = f"2026-12-26T{16 + i % 2}:30:00Z"
    render.render(rows[:9], layout="poster", size=(1080, 1080))
    assert text.count("23:30") == text.count("26 ธ.ค.") == 5
    assert text.count("00:30") == text.count("27 ธ.ค.") == 4
    with pytest.raises(render.LayoutError, match="Too many"):
        render.render(rows, layout="poster", size=(1080, 1080))


def test_grid_layout_is_independent_of_match_and_player_projections():
    rows = demo.sample()[:5]
    original = render.render(rows, layout="poster", demo=True, size=(1080, 1080))
    rows[0]["home"]["goals"] = 7
    rows[0]["away"]["candidates"][0]["xp"] = 15
    assert render.render(rows, layout="poster", demo=True, size=(1080, 1080)) == original


def test_grid_falls_back_to_a_crest_only_on_the_missing_side():
    rows = demo.sample()[:5]
    rows[1]["away"]["candidates"] = []
    with (
        patch.object(poster, "_card_badge", wraps=poster._card_badge) as badge,
        patch.object(poster, "_portrait", wraps=poster._portrait) as portrait,
    ):
        render.render(rows, layout="poster", demo=True, size=(1080, 1080))
    badge.assert_called_once()
    assert badge.call_args.args[1:3] == (rows[1], "away")
    assert portrait.call_count == 9


def test_outer_shoulder_crop_preserves_a_portrait_with_transparent_padding(monkeypatch):
    rows = demo.sample()[:4]
    card = render.Card(1080, "classic", None, True)
    home = poster.featured(card, rows[0], "home")
    read = assets.read_png
    sprite = Image.new("RGBA", (198, 230), "#11ee32")
    sheet = Image.new("RGBA", (1024, 512))
    sheet.paste(sprite, (0, 0))

    def cover(image):
        data = io.BytesIO()
        image.save(data, "PNG")

        def read_png(registry, uid):
            return data.getvalue() if uid == home["id"] else read(registry, uid)

        monkeypatch.setattr(assets, "read_png", read_png)
        return render.render(rows, layout="poster", demo=True, size=(1080, 1080))

    assert cover(sheet) == cover(sprite)


@pytest.mark.parametrize("count", range(2, 10))
@pytest.mark.parametrize("portraits", [True, False])
def test_equal_duels_in_kickoff_then_fixture_order(count, portraits, tmp_path, text):
    rows = demo.sample()[:count]
    original = deepcopy(rows)
    with (
        patch.object(poster, "_matchup", wraps=poster._matchup) as matchup,
        patch.object(poster, "_portrait", wraps=poster._portrait) as portrait,
        patch.object(poster, "_banner", wraps=poster._banner) as banner,
    ):
        png = render.render(
            rows[::-1],
            layout="poster",
            size=(1080, 1080),
            registry=tmp_path / "empty.json",
            demo=portraits,
        )
    with Image.open(io.BytesIO(png)) as im:
        assert im.format == "PNG" and im.size == (1080, 1080)
        im.verify()
    assert rows == original
    assert [call.args[1] for call in matchup.call_args_list] == rows
    sides = [(m[key]["team_code"], key) for m in rows for key in ("home", "away")]
    faces = [(call.args[1]["team_code"], call.args[2]) for call in portrait.call_args_list]
    assert faces == (sides if portraits else [])
    if not portraits:
        assert all(m[k]["short_name"] in text for m in rows for k in ("home", "away"))

    cards = [call.args[2:6] for call in matchup.call_args_list]
    assert len({(w, h) for x, y, w, h in cards}) == 1
    columns = 1 if count <= 3 else 2
    for i, (x, y, w, h) in enumerate(cards):
        assert 0 < x - w / 2 < x + w / 2 < 1080
        assert banner.call_args.args[2] + 31 < y - h / 2 < y + h / 2 < 1006
        if i >= columns:
            assert y >= cards[i - columns][1] + h
        if columns == 1 or (count % 2 and i == count - 1):
            assert x == 540
        elif i % 2:
            left_x, left_y, *_ = cards[i - 1]
            assert left_y == y and left_x + w <= x
    assert "www.thecometfpl.com" in text
    assert any("ตัวอย่างย้อนหลัง" in s for s in text) == portraits
    assert all(m[k]["name"].upper() in text for m in rows for k in ("home", "away"))


def test_dense_grid_uses_short_names_only_for_overflow(text):
    rows = demo.sample()[:9]
    rows[0]["home"]["name"] = "ทีมเจ้าบ้านที่ชื่อยาวเป็นพิเศษ"
    render.render(rows, layout="poster", demo=True, size=(1080, 1080))
    assert rows[0]["home"]["short_name"] in text
    rows[0]["home"]["name"] += "\uffff"
    with pytest.raises(render.LayoutError, match="glyph"):
        render.render(rows, layout="poster", size=(1080, 1080))


def test_pixel_wordmark_reserves_ink_and_shadow():
    card = render.Card(1080, "classic", None, False)
    card.text("VS", 540, 400, 220, 140, 130, card.gold, pixel=True)
    with pytest.raises(render.LayoutError, match="overlap"):
        card.text("เวลาไทย", 540, 400, 230, 50, 38)
    with pytest.raises(render.LayoutError, match="overflow"):
        card.text("VS", 540, 600, 45, 140, 130, card.gold, pixel=True)


@pytest.mark.parametrize("theme", render.THEMES)
def test_long_thai_names_and_mixed_coverage(derby, text, theme):
    t = derby["home"]
    t["name"] = "ทีมเจ้าบ้านที่ชื่อยาวเป็นพิเศษ"
    t["history"] = t["history"][-2:]
    t["history"][0]["provisional"] = True
    t["form"] = dict(
        played=2,
        fixtures=[r["fixture"] for r in t["history"]],
        provisional=1,
        xg=0,
        xg_n=2,
        xg_avg=0,
        xgc=1.7,
        xgc_n=2,
        xgc_avg=0.85,
    )
    render.render([derby], layout="poster", theme=theme, size=(720, 720))
    assert "0.00" in text
    assert any("MUN 2 นัด" in s and "NFO 5 นัด" in s for s in text)
    assert not any("รวมผลเบื้องต้น" in s for s in text)


def test_poster_rotates_eligible_heroes_across_fixtures_deterministically(tmp_path, derby):
    registry = tmp_path / "registry.json"
    codes = [900001, 900002, 900003]
    derby["home"]["candidates"] = [
        {"code": c, "team_code": 1, "position": "MID", "availability": "a", "xp": 6.0 - i}
        for i, c in enumerate(codes)
    ]
    for idx, c in enumerate(codes):
        buf = io.BytesIO()
        Image.new("RGBA", (64, 64), (30 + idx * 50, 80, 180, 255)).save(buf, "PNG")
        assets.register(
            registry,
            buf.getvalue(),
            kind="portrait",
            season=derby["season"],
            team_code=1,
            player_code=c,
            name=f"Player{idx}",
            position="MID",
            pose="duel",
            facing="right",
            verified=True,
            source="rotation-test",
            rights="test",
        )

    chosen_across_fixtures = set()
    for fid in range(200, 230):
        m = {**deepcopy(derby), "fixture": fid}
        first = poster.select_art(m, "home", registry)
        assert first is not None
        # Changing xP order must not alter the deterministic selection for this fixture
        m_reordered = deepcopy(m)
        m_reordered["home"]["candidates"].reverse()
        second = poster.select_art(m_reordered, "home", registry)
        assert second is not None and second["player_code"] == first["player_code"]
        chosen_across_fixtures.add(first["player_code"])

    assert chosen_across_fixtures == set(codes)

    # Explicit manual pin always overrides rotation
    pinned = deepcopy(derby)
    pinned["home"]["poster_player_code"] = 900002
    art_pin = poster.select_art(pinned, "home", registry)
    assert art_pin is not None and art_pin["player_code"] == 900002
