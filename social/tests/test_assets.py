"""Synthetic asset registration and identity tests."""

from __future__ import annotations

import hashlib
import io
import json

import pytest
from PIL import Image

from comet_social import assets
from tools import import_duels

SEASON = "2026-27"
PLAYER = {"code": 12, "team_code": 44, "position": "MID", "name": "One"}


def sample_png(color="red"):
    out = io.BytesIO()
    Image.new("RGBA", (64, 64), color).save(out, format="PNG")
    return out.getvalue()


def add(reg, kind, *, team=44, kit="home", verified=True, color="red"):
    player = {"player_code": 12, "name": "One", "position": "MID"} if kind == "portrait" else {}
    return assets.register(
        reg,
        sample_png(color),
        kind=kind,
        team_code=team,
        season=SEASON,
        source="synthetic",
        rights="test",
        verified=verified,
        kit=kit,
        **player,
    )


def test_exact_club_season_and_kit_priority(tmp_path):
    reg = tmp_path / "registry.json"
    assert assets.resolve(reg, SEASON, 44, PLAYER) is None
    badge = add(reg, "badge")
    shirt = add(reg, "shirt")
    gk = add(reg, "shirt", kit="gk")
    assert assets.resolve(reg, SEASON, 44, PLAYER, home=False) == badge
    assert assets.resolve(reg, SEASON, 44, PLAYER) == shirt
    assert assets.resolve(reg, SEASON, 44, dict(PLAYER, position="GK")) == gk
    portrait = add(reg, "portrait")
    assert assets.resolve(reg, SEASON, 44, PLAYER) == portrait
    assert assets.resolve(reg, SEASON, 44, dict(PLAYER, name="Renamed")) == portrait
    assert assets.resolve(reg, SEASON, 44, dict(PLAYER, code=99)) == shirt
    assert assets.resolve(reg, SEASON, 24, dict(PLAYER, team_code=24)) is None
    assert assets.resolve(reg, "2027-28", 44, PLAYER) is None


def test_review_version_and_hash(tmp_path):
    reg = tmp_path / "registry.json"
    pending = add(reg, "portrait", verified=False)
    assert pending["status"] == "pending"
    assert assets.resolve(reg, SEASON, 44, PLAYER) is None
    approved = assets.review(reg, pending["id"], verified=True)
    assert approved["verified_at"] and approved == assets.resolve(reg, SEASON, 44, PLAYER)
    new = add(reg, "portrait", color="green")
    assert new["version"] == 2 and new["id"] != approved["id"]
    assert assets.resolve(reg, SEASON, 44, PLAYER) == new
    old = assets.read_png(reg, approved["id"])
    assert old != assets.read_png(reg, new["id"])
    assets.review(reg, approved["id"], verified=False)
    (tmp_path / new["path"]).write_bytes(old)
    with pytest.raises(ValueError, match="hash"):
        assets.read_png(reg, new["id"])


def test_samples_are_private_preview_only(tmp_path):
    rows = assets.catalog()
    originals = [r for r in rows if r.get("pose") != "duel"]
    assert len(originals) == 29
    assert len({r["team_code"] for r in originals if r["kind"] == "badge"}) == 20
    assert len({r["player_code"] for r in originals if r["kind"] == "portrait"}) == 9
    assert all(r["status"] == "sample" for r in rows)
    assert len({r["id"] for r in rows}) == len(rows)
    assert not assets.resolve(None, SEASON, 1)
    assert assets.resolve(None, SEASON, 1, demo=True)["status"] == "sample"
    for row in rows:
        with Image.open(io.BytesIO(assets.read_png(None, row["id"]))) as im:
            assert im.mode == "RGBA" and im.getbbox()
    with pytest.raises(ValueError):
        assets.review(tmp_path / "registry.json", rows[0]["id"], verified=True)


def portrait(reg, player=PLAYER, pose="front", facing="front"):
    return assets.register(
        reg,
        sample_png(),
        kind="portrait",
        season=SEASON,
        team_code=player["team_code"],
        player_code=player["code"],
        name=player["name"],
        position=player["position"],
        source="test fixture",
        rights="test",
        verified=True,
        pose=pose,
        facing=facing,
    )


def test_directional_art_does_not_replace_legacy_portraits(tmp_path):
    reg = tmp_path / "registry.json"
    legacy = portrait(reg)
    payload = json.loads(reg.read_bytes())
    for key in ("pose", "facing"):
        del payload["assets"][0][key]
    reg.write_text(json.dumps(payload))
    right = portrait(reg, pose="duel", facing="right")
    left = portrait(reg, pose="duel", facing="left")
    assert assets.resolve(reg, SEASON, 44, PLAYER)["id"] == legacy["id"]
    assert assets.resolve(reg, SEASON, 44, PLAYER, pose="duel") == right
    assert assets.resolve(reg, SEASON, 44, PLAYER, pose="duel", home=False) == left
    assert portrait(reg)["version"] == 2
    assert portrait(reg, pose="duel", facing="left")["version"] == 2
    for pose, facing in [("duel", "front"), ("duel", "up"), ("front", "left"), ("custom", "left")]:
        with pytest.raises(ValueError):
            portrait(reg, pose=pose, facing=facing)
    with pytest.raises(ValueError):
        assets.resolve(reg, SEASON, 44, PLAYER, pose="custom")
    with pytest.raises(ValueError):
        assets.register(
            reg,
            sample_png(),
            kind="shirt",
            season=SEASON,
            team_code=44,
            pose="duel",
            facing="left",
            source="test",
            rights="test",
        )


def sheet(path, fill="red"):
    image = Image.new("RGBA", (100, 100), (30, 15, 20, 5))
    for x in (4, 57):
        for y in (3, 58):
            image.paste(fill, (x, y, x + 35, y + 33))
    image.save(path)
    return path


def test_atlas_metadata_registry_and_production_isolation(tmp_path, monkeypatch):
    monkeypatch.setattr(assets, "ROOT", tmp_path)
    monkeypatch.setattr(assets, "DUELS", tmp_path / "duels.json")
    codes = [import_duels.GW17[3]]
    png = sheet(tmp_path / "sprite.png")
    rows = import_duels.build([png], codes)
    assert rows == import_duels.build([png], codes)
    assert [r["player_code"] for r in rows] == list(codes[0])
    assert [r["team_code"] for r in rows] == [1, 17, 4, 43]
    assert [r["facing"] for r in rows] == ["right", "left"] * 2
    assert rows[0]["region"] == [4, 3, 39, 36]
    for r in rows:
        assert r["status"] == "sample" and not r["verified_at"] and r["pose"] == "duel"
        assert r["source_sha256"] == hashlib.sha256(png.read_bytes()).hexdigest()
        with Image.open(io.BytesIO(assets.read_png(None, r["id"]))) as im:
            assert im.size == (35, 33)
    p = dict(code=141746, team_code=1, position="MID", name="Bruno")
    assert assets.resolve(None, SEASON, 1, p, pose="duel") is None
    assert assets.resolve(None, SEASON, 1, p, demo=True).get("pose", "front") == "front"
    assert assets.resolve(None, SEASON, 1, p, demo=True, pose="duel") == rows[0]
    assert not assets.resolve(None, SEASON, 2, p, demo=True, kind="portrait", pose="duel")
    with pytest.raises(ValueError):
        assets.review(assets.DUELS, rows[0]["id"], verified=True)
    updated = import_duels.build([sheet(png, "green")], codes)
    assert len(updated) == 8 and updated[4]["version"] == 2
    assert assets.resolve(None, SEASON, 1, p, demo=True, pose="duel") == updated[4]
    assert assets.read_png(None, rows[0]["id"]) != assets.read_png(None, updated[4]["id"])
    reg = tmp_path / "private" / "registry.json"
    front = portrait(reg, p)
    assert assets.resolve(reg, SEASON, 1, p, demo=True, pose="duel") == front


def test_atlas_rejects_incomplete_or_conflicting_inputs(tmp_path, monkeypatch):
    monkeypatch.setattr(assets, "ROOT", tmp_path)
    monkeypatch.setattr(assets, "DUELS", tmp_path / "duels.json")
    png = sheet(tmp_path / "test.png")
    bad = tmp_path / "opaque.png"
    bad.write_bytes(sample_png())
    for codes in [[], [(1, 2, 3, 4)], [(480455,) * 4], [(480455,)]]:
        with pytest.raises(ValueError):
            import_duels.build([png], codes)
    with pytest.raises(ValueError, match="gutter"):
        import_duels.build([png, bad], import_duels.GW17[:2])
    assert not assets.DUELS.exists() and not (tmp_path / "duels").exists()


def test_reject_bad_art_and_incomplete_registry(tmp_path):
    reg = tmp_path / "registry.json"
    with pytest.raises(ValueError):
        assets.register(
            reg,
            sample_png(),
            kind="portrait",
            season=SEASON,
            team_code=2,
            source="test",
            rights="test",
        )
    with pytest.raises(ValueError):
        assets.register(
            reg, sample_png(), kind="badge", season=SEASON, team_code=2, source="test", rights=""
        )
    with pytest.raises(ValueError):
        assets.sprite(sample_png(), (-1, 0, 20, 20))
    with pytest.raises(ValueError):
        assets.sprite(b"broken")
    with pytest.raises(ValueError):
        assets.sprite(sample_png((0, 0, 0, 0)))
    with Image.open(io.BytesIO(assets.sprite(sample_png(), (4, 9, 24, 30)))) as image:
        assert image.size == (20, 21)
    assert not reg.exists()


def test_replace_failure_preserves_active_registry(tmp_path, monkeypatch):
    reg = tmp_path / "registry.json"
    add(reg, "shirt")
    original = reg.read_bytes()
    replace = assets.os.replace

    def interrupt(src, dst):
        if dst == reg:
            raise OSError("interrupted")
        replace(src, dst)

    monkeypatch.setattr(assets.os, "replace", interrupt)
    with pytest.raises(OSError):
        add(reg, "portrait")
    assert reg.read_bytes() == original
    assert not reg.with_suffix(".lock").exists()
