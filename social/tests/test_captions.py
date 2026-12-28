import json

import httpx
import pytest

from comet_social import demo
from comet_social.captions import STYLES, compose, openai_selector, poster_alt, validate


def match():
    h = {
        "short_name": "ALP",
        "name": "Alpha",
        "players": [dict(name="Lee", availability="a", xp=3.52)],
        "goals": 1.4,
    }
    a = {"short_name": "BET", "name": "Beta", "players": [], "goals": 0}
    facts = [
        dict(id=f"i{i}", text=f"Alpha ยิง {i} ประตู", validation="verified_descriptive")
        for i in (1, 2, 3)
    ]
    return {
        "season": "2026-27",
        "fixture": 1,
        "gw": 19,
        "home": h,
        "away": a,
        "kickoff_time": "2027-01-01T20:00:00Z",
        "as_of": "2026-12-28T12:00:00Z",
        "insights": facts,
        "private": "never transmit",
    }


@pytest.mark.parametrize("style", STYLES)
def test_thai_and_unchanged_lines(style):
    m = [match()]
    caption = compose(m, style)
    assert validate(caption, m) and "2 ม.ค. 03.00 น." in caption
    assert not validate(caption.replace("1.40", "2.40"), m)
    assert not validate(caption + "\nLee จะยิงแน่นอน", m)
    assert not validate(caption.replace("www.thecometfpl.com", ""), m)
    assert "#GW19" in caption
    assert validate(caption.replace(STYLES[style][1], STYLES["friendly"][1]), m)


def test_album_requires_exact_fixture_context():
    one = match()
    two = match()
    two["home"]["name"] = "River"
    two["home"]["goals"] = 4.25
    two["fixture"] = 2
    ms = [one, two]
    text = compose(ms)
    assert validate(text, ms)
    assert not validate(text.replace("4.25", "1.40"), ms)


@pytest.mark.parametrize(
    "choice", ['{"id":"i3"}', '{"id":"x"}', '{"id":"i3","value":"bogus"}', "invalid"]
)
def test_optional_provider_exact_choices_only(choice):
    ms = [match()]

    def tx(request):
        body = json.loads(request.content)
        assert "never transmit" not in body["input"]
        assert all(set(r) == {"id", "text"} for r in json.loads(body["input"]))
        assert body["store"] is False
        return httpx.Response(
            200,
            json={
                "status": "completed",
                "usage": {"input_tokens": 101, "output_tokens": 22},
                "output": [
                    {"type": "message", "content": [{"type": "output_text", "text": choice}]}
                ],
            },
        )

    usage = []
    with httpx.Client(transport=httpx.MockTransport(tx)) as client:
        selector = openai_selector(
            client, "mock", "test-key", input_usd_per_million=2, output_usd_per_million=4
        )
        result = compose(ms, selector=selector, usage=usage)
    assert usage[0]["estimated_usd"] == pytest.approx(0.00029)
    assert "bogus" not in result and validate(result, ms)
    if choice == '{"id":"i3"}':
        assert result.index("3 ประตู") < result.index("1 ประตู")
    else:
        assert result == compose(ms)


def test_failed_provider():
    def unavailable(_):
        raise httpx.ReadTimeout("no contact")

    usage = []
    ms = [match()]
    assert compose(ms, selector=unavailable, usage=usage) == compose(ms)
    assert usage[0]["outcome"] == "fallback"


def test_alert_date_survives_unchanged_capture_and_mutes_unverified_prose():
    row = match()
    row["official_at"] = "2027-01-01T16:00:00Z"
    row["home"]["alerts"] = [
        {"name": "Jones", "availability": "d", "news_added": "2027-01-01T14:00:00Z"}
    ]
    row["home"]["news"] = [{"source": "@FFScout", "summary_th": "unverified assertion"}]
    text = compose([row])
    assert "unverified" not in text and "Jones" in text and "21.00" in text
    row["official_at"] = "2027-01-01T17:00:00Z"
    assert validate(text, [row])
    row["home"]["alerts"] = []
    assert not validate(text, [row])


@pytest.mark.parametrize("style", STYLES)
def test_poster_places_chronological_form_before_historical_averages(style):
    m = next(m for m in demo.sample() if m["fixture"] == 168)
    text = compose([m], style, layout="poster", selector=lambda _: pytest.fail("No AI for posters"))
    assert validate(text, [m], layout="poster")
    assert not validate(text, [m])
    assert all(s not in text for s in ("โมเดล", "คาดการณ์", "xP"))
    assert ("รู้หรือไม่?" in text) == (style == "storytelling")
    for visible in (text, poster_alt(m)):
        assert "เก่า → ใหม่" in visible
        assert "L L W L L  •  xG 2.34" in visible
        assert "W D D D W  •  xG 1.78" in visible
    assert not validate(text.replace("L L W L L", "L L L W L"), [m], layout="poster")
    for value in ("23.30 น.", "5 นัดหลังในลีก", "xG 2.34", "xGC 1.73", "xG 1.78", "xGC 1.56"):
        assert value in text and value in poster_alt(m)
        assert not validate(text.replace(value, "100"), [m], layout="poster")
    assert not validate(text + "\nคำกล่าวอ้าง", [m], layout="poster")
    # Retain controls for question style while keeping period and evidence intact.
    edited = "\n".join(line for line in text.splitlines() if "?" not in line)
    assert validate(edited, [m], layout="poster")


def test_poster_caption_suppresses_missing_metrics_and_unverified_claims():
    m = next(m for m in demo.sample() if m["fixture"] == 168)
    m["away"]["form"]["xg_n"] = 4
    m["insights"][0]["validation"] = "insufficient"
    text = compose([m], "storytelling", layout="poster")
    assert "รู้หรือไม่?" not in text and "xG" not in text and "xG" not in poster_alt(m)
    assert "Nott'm Forest" in text and "23.30 น." in text
    assert "L L W L L" in text and "W D D D W" in poster_alt(m)


def test_form_and_averages_have_independent_coverage():
    m = next(m for m in demo.sample() if m["fixture"] == 168)
    del m["away"]["form"]["results"]
    text = compose([m], layout="poster")
    assert "MUN  •  L L W L L" in text
    assert "NFO  •  xG 1.78" in text and "W D D D W" not in text
    m["home"]["form"]["results"] = list("WLLLL")
    assert not validate(text, [m], layout="poster")
    with pytest.raises(ValueError):
        compose([m], layout="poster")


def test_short_form_only_keeps_each_sample_and_provisional_note():
    m = next(m for m in demo.sample() if m["fixture"] == 164)
    h = m["home"]
    h["history"] = h["history"][-2:]
    h["history"][0]["provisional"] = True
    h["form"] = dict(
        played=2, provisional=1, fixtures=[r["fixture"] for r in h["history"]], results=["L", "L"]
    )
    text = compose([m], layout="poster")
    for visible in (text, poster_alt(m)):
        assert "EVE 2 นัดหลัง • SUN 5 นัดหลัง" in visible
        assert "รวมผลเบื้องต้น • EVE 1 นัด" in visible
        assert "xG" not in visible and "เฉลี่ย" not in visible
    assert not validate(text.replace("EVE 2 นัดหลัง", "EVE 5 นัดหลัง"), [m], layout="poster")


def test_poster_album_guards_each_pair_and_qualifies_provisional_data():
    ms = [m for m in demo.sample() if m["fixture"] in (164, 165, 167, 170)]
    ms[0]["home"]["form"]["provisional"] = 1
    ms[0]["home"]["history"][-1]["provisional"] = True
    text = compose(ms, layout="poster")
    assert "4 คู่เตะพร้อมกัน · 26 ธ.ค. 22.00 น. เวลาไทย" in text
    assert text.count("เวลาไทย") == 1
    assert text.count("5 นัดหลังในลีก") == 1
    assert text.count("xG ") == text.count("xGC ") == len(ms) * 2
    assert "EVE  •  D L D L L  •  xG 1.39" in text
    assert not validate(text.replace("D L D L L", "L L D L D"), ms, layout="poster")
    assert text.count("รวมผลเบื้องต้น • EVE 1 นัด") == 1
    assert "รวมผลเบื้องต้น • EVE 1 นัด" in poster_alt(ms[0])
    assert not validate(text.replace("รวมผลเบื้องต้น • EVE 1 นัด", ""), ms, layout="poster")
    assert not validate(text, ms[::-1], layout="poster")
    assert not validate(text.replace("xG 1.39", "xG 1.29"), ms, layout="poster")
    assert not validate(text, ms + [dict(ms[0], gw=18)], layout="poster")
    ms[0]["home"]["form"]["xgc_n"] = 3
    mixed = compose(ms, layout="poster")
    assert "EVE  •  D L D L L\nSUN  •  L L W D D\nรวมผลเบื้องต้น • EVE 1 นัด" in mixed
    assert "FUL  •  L D D L L  •  xG" in mixed
    assert "รวมผลเบื้องต้น • EVE 1 นัด" in poster_alt(ms[0])
    assert not validate(text, ms, layout="poster")


def test_poster_session_keeps_each_kickoff_across_bangkok_midnight():
    one = match()
    two = dict(match(), fixture=2, kickoff_time="2027-01-01T17:30:00Z")
    one["kickoff_time"] = "2027-01-01T16:30:00Z"
    two["home"]["name"] = "River"
    text = compose([one, two], layout="poster")
    assert "เตะพร้อมกัน" not in text and text.count("เวลาไทย") == 2
    assert "Alpha พบ Beta · 1 ม.ค. 23.30 น." in text
    assert "River พบ Beta · 2 ม.ค. 00.30 น." in text
    assert not validate(text.replace("00.30", "23.30"), [one, two], layout="poster")
