"""Network-free checks for the isolated upcoming-gameweek review tool."""

import gzip
import json
from copy import deepcopy

import pytest
import yaml
from test_facts import NOW, inputs  # noqa: F401 - shared synthetic fixture
from test_sources import release

from comet_social import demo, render
from comet_social.series import Matchday, minutes
from comet_social.sources import instant, utc
from comet_social.store import digest
from tools import upcoming


def test_manual_workflow_has_no_schedule_credentials_or_raw_upload():
    path = upcoming.ROOT.parent / ".github/workflows/matchday-preview.yml"
    text = path.read_text("utf-8")
    wf = yaml.load(text, Loader=yaml.BaseLoader)
    assert list(wf["on"]) == ["workflow_dispatch"]
    assert wf["on"]["workflow_dispatch"]["inputs"]["fresh_capture"]["default"] == "false"
    assert wf["permissions"] == {"contents": "read"}
    assert "secrets." not in text and "FACEBOOK_" not in text
    steps = wf["jobs"]["preview"]["steps"]
    assert steps[0]["with"]["persist-credentials"] == "false"
    uploads = [s["with"] for s in steps if s.get("uses", "").startswith("actions/upload-artifact@")]
    assert [s["path"] for s in uploads] == ["${{ runner.temp }}/review/"]


@pytest.fixture
def public(inputs):  # noqa: F811
    inputs["offline"] = False
    inputs["provenance"].update(generation="test", offline=False)
    return inputs


def test_verified_replay_must_include_both_source_hashes(tmp_path):
    for key, raw in release().items():
        if key.startswith("live-fpl/"):
            filename = "reporting.json" if key.endswith("current.json") else key.rsplit("/", 1)[-1]
            (tmp_path / filename).write_bytes(raw)
    assert len(upcoming.read_capture(tmp_path)["fixtures"]) == 380
    (tmp_path / "fixtures.json.gz").write_bytes(gzip.compress(b"[]"))
    with pytest.raises(ValueError, match="digest mismatch"):
        upcoming.read_capture(tmp_path)


def test_separate_rehearsal_preserves_public_holds_and_never_opens_private_state(
    public, tmp_path, monkeypatch
):
    monkeypatch.setenv("CONTENT_AUTOMATION_ENABLED", "true")
    monkeypatch.setenv("CONTENT_PUBLISH_MODE", "FULL_AUTO")
    monkeypatch.setenv("CONTENT_EMERGENCY_STOP", "false")
    monkeypatch.setenv("CONTENT_STATE", str(tmp_path / "private"))
    fresh = deepcopy(public["official"])
    public["official"].update(captured_at=utc(NOW - minutes(91)), capture_id="old")
    original = deepcopy(public)
    folder = tmp_path / "held"
    held = upcoming.export(folder, public, NOW)
    codes = ["availability_stale", "official_capture_stale"]
    assert held["sessions"][0]["holds"] == codes
    assert "official_capture_stale" in (folder / "index.html").read_text("utf-8")
    assert not list(folder.glob("**/*.png")) and not list(folder.glob("**/caption.txt"))
    labels = []
    draw = render.Card.text

    def capture(self, text, *args, **kwargs):
        labels.append(text)
        return draw(self, text, *args, **kwargs)

    monkeypatch.setattr(render.Card, "text", capture)
    folder = tmp_path / "fresh"
    result = upcoming.export(folder, public, NOW, fresh)
    assert sorted(result["public_checks"]["16"]) == codes
    assert result["public_capture"]["id"] == "old" and result["local_capture"]["id"] == "test"
    assert result["queued"] is False and result["mode"] == "DRY_RUN"
    assert result["sessions"][0]["files"] == ["16.png"]
    assert any("ฉบับร่าง" in t for t in labels)
    assert not any("ย้อนหลัง" in t for t in labels)
    evidence = json.loads((folder / "16/evidence.json").read_bytes())
    assert evidence["source"]["offline"] is True
    assert evidence["source"]["official_source"] == "local_replay"
    assert evidence["images"]["16.png"] == digest((folder / "16/16.png").read_bytes())
    assert evidence["caption_sha256"] == digest((folder / "16/caption.txt").read_bytes())
    assert public == original and not (tmp_path / "private").exists()
    with pytest.raises(FileExistsError):
        upcoming.export(folder, public, NOW)


def test_older_different_season_stale_and_future_copies(public, tmp_path):
    source = public["official"]
    for invalid in [dict(season="2025-26"), dict(captured_at=utc(NOW - minutes(20)))]:
        with pytest.raises(ValueError, match="season|predates"):
            upcoming.export(tmp_path / "review", public, NOW, {**source, **invalid})
    source["captured_at"] = utc(NOW - minutes(140))
    for age in (91, -1):
        path = tmp_path / str(age)
        result = upcoming.export(
            path, public, NOW, dict(source, captured_at=utc(NOW - minutes(age)))
        )
        assert "availability_stale" in result["sessions"][0]["holds"]
        assert not list(path.glob("**/*.png"))


def test_album_all_or_nothing_and_bangkok_spacing(public, tmp_path, monkeypatch):
    rows = demo.sample()[:3]
    ko = instant("2026-12-26T19:30:00Z")
    for i, row in enumerate(rows):
        row["kickoff_time"] = utc(ko + minutes(45 if i == 2 else 0))
    monkeypatch.setattr(Matchday, "discover", staticmethod(lambda *args: rows))
    folder = tmp_path / "drafts"
    first, second = upcoming.export(folder, public, NOW)["sessions"]
    assert first["files"][0] == "cover.png" and len(first["files"]) == 3
    assert instant(second["earliest"]) - instant(first["earliest"]) == minutes(60)
    assert instant(second["earliest"]) - instant(second["target"]) == minutes(15)
    assert "2026-12-27T01:30:00+07:00" in (folder / "calendar.csv").read_text("utf-8-sig")
    assert not any("upcoming_preview" in m for m in rows)
    rows[0]["blocks"] = ["score_mismatch"]
    first, second = upcoming.export(tmp_path / "held", public, NOW)["sessions"]
    assert first["holds"] == ["score_mismatch"] and not first["files"]
    assert not (tmp_path / "held" / first["id"]).exists()
    assert second["earliest"] == second["target"]
    with pytest.raises(render.LayoutError, match="Fixture blocked"):
        render.render(rows[:2], demo=True, layout="poster")


def test_rollback_leaves_no_partial_set(public, tmp_path, monkeypatch):
    def fail(*args):
        raise ValueError("missing font")

    monkeypatch.setattr(Matchday, "graphics", staticmethod(fail))
    with pytest.raises(ValueError, match="missing font"):
        upcoming.export(tmp_path / "review", public, NOW)
    assert not list(tmp_path.iterdir())
