"""Poster-specific text, art direction, sample isolation and calendar coverage."""

import io
from copy import deepcopy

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
    assert any("รวมผลเบื้องต้น" in s and "MUN 1 นัด" in s for s in text)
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
    assert any("รวมผลเบื้องต้น" in s for s in text)
