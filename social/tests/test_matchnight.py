"""Offline checks of independent, manually grouped Matchday exports."""

from copy import deepcopy
from zipfile import ZipFile

import pytest

from comet_social import captions, demo, render
from comet_social.series import Matchday, minutes
from comet_social.sources import instant, utc
from tools import matchnight

NOW = instant("2026-12-31T02:00:00Z")
DATA = {"offline": False, "provenance": {"offline": False}}
IDS = [167, 164, 165]


@pytest.fixture
def games(monkeypatch):
    rows = [m for m in demo.sample() if m["fixture"] in IDS]
    for m in rows:
        m["kickoff_time"] = utc(NOW + minutes(1095 if m["fixture"] == 167 else 1050))
    monkeypatch.setattr(Matchday, "discover", staticmethod(lambda *args: rows))
    return rows


def test_new_year_mixed_times_clean_files_and_recheck(games, tmp_path, monkeypatch):
    monkeypatch.setenv("CONTENT_PUBLISH_MODE", "FULL_AUTO")
    monkeypatch.setenv("CONTENT_AUTOMATION_ENABLED", "true")
    original = deepcopy(games)
    labels = []
    text = render.Card.text

    def track(self, label, *args, **kwargs):
        labels.append(label)
        return text(self, label, *args, **kwargs)

    monkeypatch.setattr(render.Card, "text", track)
    state = tmp_path / "unused"
    files, receipt = matchnight.prepare(DATA, NOW, IDS, state)
    assert not state.exists() and games == original and not receipt["queued"]
    assert not receipt["portraits"]
    assert not any("ฉบับร่าง" in s or "ย้อนหลัง" in s for s in labels)
    assert list(files)[:4] == [
        "01-cover.png",
        "02-fixture-164.png",
        "03-fixture-165.png",
        "04-fixture-167.png",
    ]
    caption = files["caption.txt"].decode()
    assert "31 ธ.ค. ต่อเช้ามืดวันที่ 1 ม.ค." in caption
    assert caption.count("02:30") == 2 and caption.count("03:15") == 1
    assert "เบื้องต้น" not in caption
    folder = tmp_path / "out"
    matchnight.save(folder, files, receipt)
    with ZipFile(folder / "matchday.zip") as z:
        assert z.namelist() == list(files)
    matchnight.check(folder, files)
    with pytest.raises(FileExistsError):
        matchnight.save(folder, files, receipt)
    with pytest.raises(ValueError, match="changed"):
        matchnight.check(folder, {**files, "caption.txt": b"changed"})
    (folder / "01-cover.png").write_bytes(b"changed")
    with pytest.raises(ValueError, match="changed"):
        matchnight.check(folder, files)


def test_group_must_still_be_intact_and_fresh(games, tmp_path):
    for ids in ([164], [164, 164], [164, 990]):
        with pytest.raises(ValueError):
            matchnight.prepare(DATA, NOW, ids, tmp_path)
    with pytest.raises(ValueError, match="public"):
        matchnight.prepare(dict(DATA, offline=True), NOW, IDS, tmp_path)
    with pytest.raises(ValueError, match="window"):
        matchnight.prepare(DATA, NOW + minutes(1050), IDS, tmp_path)
    games[0]["kickoff_time"] = utc(NOW + minutes(800))
    with pytest.raises(ValueError, match="split"):
        matchnight.prepare(DATA, NOW, IDS, tmp_path)
    games[0]["blocks"] = ["availability_stale"]
    with pytest.raises(ValueError, match="availability_stale"):
        matchnight.prepare(DATA, NOW, IDS, tmp_path)


def test_missing_averages_and_provisional_counts(games):
    for m in games:
        for side in ("home", "away"):
            m[side]["history"][-1]["provisional"] = True
            m[side]["form"]["provisional"] = 1
    assert "รวมผลเบื้องต้นทีมละ 1 นัด" in matchnight._caption(games)
    games[0]["home"]["form"]["xgc_n"] = 4
    fallback = matchnight._caption(games)
    assert "เฉลี่ยต่อเกมจาก 5 นัดเดียวกัน" not in fallback
    assert captions.validate(fallback, games, layout="poster")
