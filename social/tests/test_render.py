"""Offline regression checks for the actual type renderer and approved layouts."""

from __future__ import annotations

import hashlib
import io
from contextlib import closing
from copy import deepcopy

import pytest
from PIL import Image

from comet_social import assets, demo, store
from comet_social import render as r
from comet_social.config import Settings
from comet_social.delivery import Delivery
from comet_social.facebook import MockPublisher
from comet_social.series import Matchday, minutes
from comet_social.sources import instant


def fixture(fid=100):
    match = {
        "fixture": fid,
        "kickoff_time": "2026-12-26T16:30:00Z",
        "season": "2026-27",
        "gw": 17,
        "updated_at": "2026-12-25T09:00:00Z",
        "status": "scheduled",
        "blocks": [],
        "insights": [{"text": "ตัวอย่างสถิติที่ใช้ทดสอบสระและวรรณยุกต์"}],
    }
    for name, code in (("home", 1), ("away", 17)):
        match[name] = {
            "team_code": code,
            "name": "ชื่อทีมยาวสำหรับทดสอบ",
            "short_name": "ABC",
            "goals": 1.03,
            "cs": 0.21,
            "form": {
                "played": 3,
                "gf": 0,
                "ga": 1,
                "results": ["D", "D", "L"],
                "cs": 2,
                "xg": 1.99,
                "xg_n": 2,
                "xgc": 2.4,
                "xgc_n": 3,
                "provisional": 1,
            },
            "players": [
                {
                    "name": "Fernandez-Pardo",
                    "availability": "a",
                    "team_code": code,
                    "code": 141746 if code == 1 else 222531,
                    "position": "MID",
                    "xp": 4.82,
                }
            ],
        }
    return match


@pytest.mark.parametrize("style", r.LAYOUTS)
def test_png_deterministic_for_each_layout(style):
    group = style in ("session", "cover")
    matches = [fixture(n) for n in range(5 if group else 1)]
    original = deepcopy(matches)
    size = (1080, 1080 if group else 1350)
    png = r.render(matches, layout=style, demo=True, size=size)
    assert png == r.render(matches[::-1], layout=style, demo=True, size=size)
    with Image.open(io.BytesIO(png)) as im:
        assert im.size == size and im.mode == "RGB" and im.format == "PNG"
        assert len(im.getcolors(maxcolors=500_000)) > 1024
    assert matches == original


@pytest.mark.parametrize(
    ("theme", "size"),
    [
        ("daydream", (1080, 1920)),
        ("night", (720, 720)),
        ("christmas", (1080, 1350)),
        ("new_year", (900, 1350)),
    ],
)
def test_other_aspects_themes_empty_optional_metrics(theme, size):
    m = fixture()
    m["away"].update(players=[], cs=None, form={})
    m["insights"] = []
    png = r.render([m], theme=theme, size=size)
    with Image.open(io.BytesIO(png)) as im:
        assert im.size == size


def test_art_identity_and_thai_shaping():
    assert (
        hashlib.sha256(r._comet().tobytes()).hexdigest()
        == "6987b7cd04631db972a824a2fa481434caf2074e0c23ce7569a766d8a274c3c1"
    )
    assert (
        hashlib.sha256(r._wordmark("MATCHDAY", "#ffdb39", 15).tobytes()).hexdigest()
        == "bcf978a7f06b804ac783af891adc8bc76ec388dc8f056655da9583bf292fd1ac"
    )
    assert r._font(42).layout_engine == r.ImageFont.Layout.RAQM
    card = r.Card(1350, "classic", None, True)
    card.text("พื้นที่ผู้เล่นทีมเยือน", 540, 300, 660, 80, 60)
    assert card.boxes[0][1] >= 260 and card.boxes[0][3] <= 340
    with pytest.raises(r.LayoutError, match="overlap"):
        card.text("คำอธิบาย", 540, 300, 650, 80, 50)
    with pytest.raises(r.LayoutError, match="overflow"):
        card.text("วิเคราะห์" * 20, 540, 600, 65, 50, 60)
    with pytest.raises(r.LayoutError, match="glyph"):
        card.text("\uffff", 540, 300, 660, 80, 60)


def test_freshness_and_validity():
    match = fixture()
    with pytest.raises(r.LayoutError):
        r.render([dict(match, status="started")])
    with pytest.raises(r.LayoutError):
        r.render([dict(match, blocks=["stale"])])
    with pytest.raises(r.LayoutError):
        r.render([match, match], layout="cover")
    with pytest.raises(r.LayoutError):
        r.render([dict(match, kickoff_time=None)])
    with pytest.raises(r.LayoutError):
        r.render([match], size=(99, 99))
    with pytest.raises(r.LayoutError):
        r._number(2, percent=True)
    assert r._number(0) == "0" and r._number(None) == "—"
    p = match["home"]["players"][0]
    p["availability"] = "i"
    with pytest.raises(r.LayoutError):
        r.render([match])
    p.update(availability="a", team_code=999)
    with pytest.raises(r.LayoutError):
        r.render([match])


def test_midnight_and_missing_measurements(monkeypatch):
    calls = []
    original = r.Card.text

    def check(self, value, *args, **kwargs):
        calls.append(value)
        original(self, value, *args, **kwargs)

    monkeypatch.setattr(r.Card, "text", check)
    r.render([fixture(), dict(fixture(101), kickoff_time="2026-12-26T17:30:00Z")], layout="cover")
    assert {"23:30", "00:30", "26 ธ.ค.", "27 ธ.ค."} <= set(calls)
    r.render([fixture()])
    assert "—  /  2.40" in calls and "0  /  1" in calls
    assert any("รวมผลเบื้องต้น" in s for s in calls)
    assert "ประตูเฉลี่ยที่คาด" in calls


def test_dense_album_and_custom_height_with_provisional_results():
    match = fixture()
    match["home"]["short_name"] = "WHU"
    match["home"]["form"].update(gf_avg=0, ga_avg=0.33, xgc_avg=0.8)
    r.render([dict(match, fixture=n) for n in range(9)], layout="cover", size=(1080, 1080))
    r.render([match], layout="stats", size=(1080, 1230))


def test_album_keeps_one_page_per_match_on_overflow(tmp_path):
    normal, crowded = fixture(), fixture(101)
    crowded["insights"] = [{"text": "ตัวอย่างการทดสอบพื้นที่ข้อความ" * 5}]
    cfg = Settings(directory=tmp_path)
    opts = {"layout": "session", "theme": "classic"}
    album = Matchday.graphics([normal, crowded], opts, cfg)
    assert album == [
        r.render([normal, crowded], layout="session", size=(1080, 1080)),
        r.render([normal]),
        r.render([crowded], layout="stats"),
    ]
    assert Matchday.graphics([crowded], {**opts, "layout": "single"}, cfg) == [
        album[2],
        r.render([crowded], layout="spotlight"),
    ]
    crowded["insights"] = [{"text": "\uffff"}]
    with pytest.raises(r.LayoutError, match="glyph"):
        Matchday.graphics([normal, crowded], opts, cfg)


@pytest.mark.parametrize("during_upload", [False, True])
def test_revoked_art_cannot_pass_final_delivery_gate(tmp_path, during_upload):
    cfg = demo.settings(tmp_path, simulate=True)
    m = next(m for m in demo.sample() if m["fixture"] == 168)
    now = instant(m["kickoff_time"]) - minutes(175)
    store.migrate(cfg.directory)
    png = io.BytesIO()
    Image.new("RGBA", (64, 64), "red").save(png, "PNG")
    badge = assets.register(
        cfg.registry,
        png.getvalue(),
        kind="badge",
        season=m["season"],
        team_code=m["home"]["team_code"],
        source="synthetic",
        rights="test",
        verified=True,
    )

    def revoke():
        assets.review(cfg.registry, badge["id"], verified=False)

    class Publisher(MockPublisher):
        def validate_permissions(self):
            if during_upload:
                revoke()
            return super().validate_permissions()

    with closing(store.connect(cfg.directory)) as db:
        svc = Delivery(db, cfg, lambda: now)
        (jid,) = svc.plan([m], now)
        job = svc.job(jid)
        svc.action({"action": "approve", "job": jid, "version": job["version"]})
        now = instant(job["due"])
        publisher = Publisher()
        if not during_upload:
            revoke()
        assert svc.allowed(svc.job(jid), now)
        assert not svc.send(jid, [m], publisher, now)
        assert not publisher.posts
        assert svc.job(jid)["attempts"] == int(during_upload)
