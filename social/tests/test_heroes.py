"""Private Matchday artwork and the ordinary Studio/manual rendering paths."""

from copy import deepcopy

import pytest
from PIL import ImageOps

from comet_social import assets, demo, poster, render
from comet_social.config import Settings
from comet_social.series import Matchday, options
from comet_social.sources import instant
from tools import install_heroes, matchnight


@pytest.fixture(scope="module")
def library(tmp_path_factory):
    state = tmp_path_factory.mktemp("heroes")
    cfg = Settings(directory=state)
    assert install_heroes.install(state, rights="offline render test", verified=True) == 20
    return cfg


def test_private_heroes_are_bound_to_the_reviewed_sheet(library):
    rows = assets._rows(library.registry)
    assert len(rows) == len({r["team_code"] for r in rows}) == 20
    for r in rows:
        assert r["status"] == "verified" and r["pose"] == "duel"
        assert r["rights"] == "offline render test" and r["mirror_safe"]
        assert r["review_sheet"] == install_heroes.REVIEWED
        assert assets.read_png(library.registry, r["id"])
    assert all(r["status"] == "sample" for r in assets.catalog())
    assert not assets.resolve(library.registry, "2026-27", 1, kind="badge")


def test_import_does_not_promote_pending_or_rejected_rows(tmp_path):
    reg = Settings(directory=tmp_path).registry
    assert install_heroes.install(tmp_path, rights="test only") == 20
    row = assets._rows(reg)[0]
    assert row["status"] == "pending"
    assets.review(reg, row["id"], verified=False)
    before = reg.read_bytes()
    assert install_heroes.install(tmp_path, rights="test", verified=True) == 0
    assert reg.read_bytes() == before


def test_changed_mapping_and_interrupted_import_leave_no_partial_registry(tmp_path, monkeypatch):
    reg = Settings(directory=tmp_path).registry
    with monkeypatch.context() as patch:
        patch.setattr(install_heroes, "REVIEWED", "another sheet")
        with pytest.raises(ValueError, match="Hero set changed"):
            install_heroes.install(tmp_path, rights="test")
    assert not reg.exists()
    original = assets._write

    def fail(path, data):
        if path.parent == reg.parent / "library" and any(path.parent.glob("*.png")):
            raise OSError("interrupted")
        original(path, data)

    monkeypatch.setattr(assets, "_write", fail)
    with pytest.raises(OSError, match="interrupted"):
        install_heroes.install(tmp_path, rights="test")
    assert not reg.exists() and not reg.with_suffix(".lock").exists()


def test_hero_outside_top_three_keeps_analytics_and_respects_pins(library):
    match = next(m for m in demo.sample() if m["fixture"] == 163)
    team = match["home"]
    assert 209400 not in [p["code"] for p in team["players"]]
    original = deepcopy(match)
    row = poster.select_art(match, "home", library.registry)
    assert row["player_code"] == 209400 and match == original
    team["poster_player_code"] = team["players"][0]["code"]
    assert poster.select_art(match, "home", library.registry) is None
    team.pop("poster_player_code")
    hero = next(p for p in team["candidates"] if p["code"] == 209400)
    for field, wrong in [("availability", "i"), ("team_code", 1), ("position", "GK")]:
        saved = hero[field]
        hero[field] = wrong
        assert poster.select_art(match, "home", library.registry) is None
        hero[field] = saved
    assert not poster.select_art(dict(match, season="2027-28"), "home", library.registry)


def test_only_plain_reviewed_kits_may_be_reflected(library):
    card = render.Card(1080, "classic", library.registry, False)
    row = next(r for r in assets._rows(library.registry) if r["facing"] == "right")
    home = poster._portrait(card, row, "home", 200, 200)
    away = poster._portrait(card, row, "away", 200, 200)
    assert home.tobytes() != away.tobytes() == ImageOps.mirror(home).tobytes()
    private = {k: v for k, v in row.items() if k != "mirror_safe"}
    assert poster._portrait(card, private, "away", 200, 200).tobytes() == home.tobytes()


def test_same_heroes_in_studio_cover_tiles_and_manual_receipt(library, monkeypatch):
    games = [m for m in demo.sample() if m["fixture"] in (163, 170)]
    for m in games:
        m["kickoff_time"] = "2026-12-30T20:15:00Z"
    monkeypatch.setattr(Matchday, "discover", staticmethod(lambda *args: games))
    seen = []
    portrait = poster._portrait

    def record(card, art, *args):
        seen.append(art["player_code"])
        return portrait(card, art, *args)

    monkeypatch.setattr(poster, "_portrait", record)
    data = {"offline": False, "provenance": {"offline": False}}
    files, receipt = matchnight.prepare(
        data, instant("2026-12-30T15:00:00Z"), [163, 170], library.directory
    )
    assert seen[:4] == seen[4:] == list(receipt["portraits"].values())
    assert len(set(seen)) == 4
    assert all(a["kind"] == "portrait" and a["sha256"] for a in receipt["artwork"].values())
    assert "03:15" in files["caption.txt"].decode()
    opts = options(library.policy)
    matches = Matchday.select(sorted(games, key=lambda m: m["fixture"]), opts)
    assert Matchday.graphics(matches, opts, library) == [
        data for name, data in files.items() if name.endswith(".png")
    ]
