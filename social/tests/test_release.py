"""Review the delivered bundle and the files selected for the private container."""

import csv
import hashlib
import json
import os
import shutil
import subprocess
import sys
from collections import Counter

import yaml
from PIL import Image

from comet_social import demo
from comet_social.config import ROOT
from tools import review_duels


def test_review_bundle_only_contains_labelled_sample_cutouts(tmp_path):
    folder = tmp_path / "portraits"
    review_duels.export(folder)
    rows = json.loads((folder / "duels.json").read_bytes())["assets"]
    assert len(rows) == len({r["team_code"] for r in rows}) == 20
    for i, row in enumerate(rows):
        assert row["facing"] == ("right" if i % 2 == 0 else "left")
        assert row["status"] == "sample" and not row["verified_at"]
        assert hashlib.sha256((folder / row["path"]).read_bytes()).hexdigest() == row["sha256"]
    with Image.open(folder / "review.png") as review:
        assert review.size == (1080, 1690)
        review.verify()


def test_export_complete_offline_gallery(tmp_path):
    folder = tmp_path / "review"
    demo.export(folder)
    with (folder / "calendar.csv").open(encoding="utf-8-sig", newline="") as f:
        slots = list(csv.DictReader(f))
    assert len(slots) == 7
    assert all(s["Historical demo"] == "DRY_RUN" for s in slots)
    assert sorted(int(id_) for s in slots for id_ in s["Fixture IDs"].split("-")) == list(
        range(161, 171)
    )
    assert len(list(folder.glob("*/caption.txt"))) == 7
    assert len(list(folder.glob("album/*.png"))) == 5
    with Image.open(folder / "album-study.png") as study:
        assert study.size == (1080, 900)
        study.verify()
    with Image.open(folder / "badge-fallback.png") as fallback:
        assert fallback.size == (1080, 1080)
        fallback.verify()
    sizes = Counter()
    for path in folder.glob("*/*.png"):
        with Image.open(path) as png:
            assert png.format == "PNG"
            sizes[png.size] += 1
            png.verify()
    assert sizes == {(1080, 1350): 8, (1080, 1080): 5, (1080, 1920): 1}
    page = (folder / "index.html").read_text("utf-8")
    assert "<script" not in page and page.count("<article ") == 7
    for s in slots:
        ids = s["Fixture IDs"]
        post = folder / ("album" if "-" in ids else ids)
        assert "ตัวอย่างย้อนหลัง" in (post / "caption.txt").read_text("utf-8")
        evidence = json.loads((post / "evidence.json").read_text("utf-8"))
        assert evidence["offline"] and all(src["offline"] for src in evidence["sources"])
        assert [p["fixture"] for p in evidence["posters"]] == [int(n) for n in ids.split("-")]
        for p in evidence["posters"]:
            for side in ("home", "away"):
                assert len(p[side]["fixtures"]) == p["per_match"][side]["played"] == 5
                assert len(p[side]["results_oldest_first"]) == 5
                assert set(p[side]["results_oldest_first"]) <= {"W", "D", "L"}
                assert p[side]["illustration"]["pose"] == "duel"
                assert p[side]["illustration"]["status"] == "sample"
        assert evidence["images"] == [
            hashlib.sha256((post / n).read_bytes()).hexdigest() for n in s["Images"].split()
        ]
    receipts = json.loads((folder / "mock-results.json").read_text("utf-8"))
    assert len(receipts) == 3 and all(r["simulated"] for r in receipts)


def test_runtime_context_without_private_data_or_samples(tmp_path):
    """Approximate the allowlist using an empty directory, independently of Docker."""
    patterns = (ROOT / "Dockerfile.dockerignore").read_text().splitlines()
    assert patterns[0] == "**"
    for line in patterns[1:]:
        assert line.startswith("!")
        for path in ROOT.parent.glob(line[1:]):
            assert path.is_file()
            target = tmp_path / path.relative_to(ROOT.parent)
            target.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(path, target)
    root = tmp_path / "social"
    assert not (root / "examples").exists()
    assert not (root / "assets/examples.json").exists()
    assert not (root / "assets/duels.json").exists()
    assert not (root / "assets/duels").exists()
    assert (root / "assets/stadiums/impact.png").is_file()
    assert not (root / ".env").exists()
    assert (root / "studio/app.js").is_file()
    assert (root / "assets/fonts/OFL.txt").is_file()
    compose = yaml.safe_load((ROOT / "compose.yaml").read_text("utf-8"))
    svc = compose["services"]["studio"]
    assert (
        svc["read_only"]
        and svc["ports"] == ["127.0.0.1:8787:8787"]
        and svc["profiles"] == ["studio"]
    )
    safe = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("CONTENT_", "FACEBOOK_", "OPENAI_", "PYTHON"))
    }
    safe.update(CONTENT_STATE=str(tmp_path / "state"), CONTENT_ADMIN_TOKEN="synthetic_" * 6)
    subprocess.run(
        [sys.executable, "-m", "comet_social", "migrate"],
        cwd=root,
        check=True,
        env=safe,
        timeout=30,
    )
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            """
import sys,json
from comet_social import assets,config,insights,render,studio
cfg=config.load_settings()
assert not cfg.enabled and cfg.stop and cfg.policy.mode=="DRY_RUN"
assert not assets.catalog(cfg.registry)
assert insights._rules()["season"]=="2026-27"
studio.create_app(cfg)
print(render.render([json.load(sys.stdin)],layout="poster",registry=cfg.registry,demo=False)[:4].hex())
""",
        ],
        cwd=root,
        check=True,
        timeout=30,
        env=safe,
        input=json.dumps(demo.sample()[0]).encode(),
        stdout=subprocess.PIPE,
    )
    assert result.stdout.strip() == b"89504e47"
