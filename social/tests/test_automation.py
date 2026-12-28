"""Delivery and scheduling scenarios against the isolated historical replay."""

import io
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from threading import Barrier
from unittest.mock import Mock

import pytest
from PIL import Image
from pydantic import ValidationError

from comet_social import captions, demo, series
from comet_social.config import BKK, Policy, load_settings
from comet_social.delivery import Delivery
from comet_social.engine import Conflict
from comet_social.facebook import MockPublisher
from comet_social.series import Matchday, minutes
from comet_social.sources import instant, utc
from comet_social.store import connect, migrate


@pytest.fixture
def match():
    return next(x for x in demo.sample() if x["fixture"] == 168)


@pytest.fixture
def runner(tmp_path, match):
    settings = demo.settings(tmp_path, True)
    migrate(tmp_path)
    migrate(tmp_path)
    clock = [instant(match["kickoff_time"]) - minutes(175)]
    with closing(connect(tmp_path)) as db:
        yield Delivery(db, settings, lambda: clock[0]), clock


def prepare(runner, matches, approve=True):
    svc, clock = runner
    (jid,) = svc.plan(matches, clock[0])
    j = svc.job(jid)
    assert j["state"] == "review"
    if approve:
        svc.action(dict(job=jid, version=j["version"], action="approve"))
    clock[0] = instant(j["due"])
    return jid


def test_safe_defaults_and_bangkok_clock(monkeypatch):
    for name in [
        "CONTENT_AUTOMATION_ENABLED",
        "CONTENT_EMERGENCY_STOP",
        "CONTENT_CONFIG",
        "CONTENT_PUBLISH_MODE",
        "CONTENT_SERIES",
    ]:
        monkeypatch.delenv(name, raising=False)
    cfg = load_settings()
    assert not cfg.enabled and cfg.stop and cfg.policy.mode == "DRY_RUN"
    assert cfg.policy.layout == Policy().layout == "poster"
    assert instant("2026-07-12T15:00:00+01:00").astimezone(BKK).hour == 21
    assert instant("2026-12-12T15:00:00+00:00").astimezone(BKK).hour == 22
    assert Policy(windows=((0, 60),)).in_window(instant("2026-12-26T17:01:00Z"))
    assert not Policy(windows=((0, 60),)).in_window(instant("2026-12-26T18:00:00Z"))
    with pytest.raises(ValidationError):
        Policy(cutoff=120)
    with pytest.raises(ValidationError):
        Policy(windows=((0, 1441),))
    with pytest.raises(ValidationError):
        Policy(layout="unverified")


def test_poster_selection_pins_only_the_explicit_player(match):
    code = match["home"]["candidates"][-1]["code"]
    edits = {"players": {"168-home": code}}
    (selected,) = Matchday.select([match], series.options(Policy(), edits))
    assert selected["home"]["poster_player_code"] == selected["home"]["players"][0]["code"] == code
    assert "poster_player_code" not in selected["away"]
    assert "poster_player_code" not in match["home"]
    for opts in (series.options(Policy()), series.options(Policy(layout="single"), edits)):
        (automatic,) = Matchday.select([selected], opts)
        assert "poster_player_code" not in automatic["home"]


@pytest.mark.parametrize("manual", [False, True])
def test_layout_migration_preserves_choices_and_rechecks_approval(runner, match, manual):
    svc, clock = runner
    legacy = svc.cfg.model_copy(update={"policy": svc.p.model_copy(update={"layout": "single"})})
    old = Delivery(svc.db, legacy, svc.clock)
    (jid,) = old.plan([match], clock[0])
    if manual:
        old.action(
            dict(
                action="regenerate",
                job=jid,
                version=old.require_job(jid)["version"],
                options={"layout": "single"},
            )
        )
    previous = old.require_job(jid)
    assert "xP" in old.version(previous)["caption"]
    old.action(dict(action="approve", job=jid, version=previous["version"]))
    assert svc.plan([match], clock[0]) == [jid]
    current = svc.require_job(jid)
    layout = "single" if manual else "poster"
    assert json.loads(current["options"])["layout"] == layout
    assert current["state"] == "review" and current["version"] != previous["version"]
    assert not svc.allowed(current, instant(current["due"]))
    assert "xP" in old.version(previous)["caption"]
    svc.action(dict(action="approve", job=jid, version=current["version"]))
    clock[0] = instant(current["due"])
    publisher = MockPublisher()
    publisher.publish = Mock(wraps=publisher.publish)
    assert svc.send(jid, [match], publisher, clock[0])
    (png,), text, (alt,) = publisher.publish.call_args.args
    with Image.open(io.BytesIO(png)) as im:
        assert im.size == (1080, 1350)
    assert captions.validate(text, [match], layout=layout)
    assert ("xP" in text) == manual
    assert ("ประตูคาดการณ์" in alt) == manual
    if not manual:
        assert alt == captions.poster_alt(match)


def test_poster_artwork_is_bound_to_content_version(tmp_path, monkeypatch):
    monkeypatch.setattr(series, "ROOT", tmp_path)
    stadiums = tmp_path / "assets/stadiums"
    themes = tmp_path / "assets/themes"
    for folder in (stadiums, themes):
        folder.mkdir(parents=True)
    (stadiums / "classic.png").write_bytes(b"classic")
    (themes / "palettes.json").write_bytes(b"{}")
    (themes / "clubs.json").write_bytes(b"{}")
    (stadiums / "night.png").write_bytes(b"night")

    build = series.template_digest.__wrapped__  # Simulate fresh processes without changing caches.
    with pytest.raises(FileNotFoundError, match="impact.png"):
        build()
    (stadiums / "impact.png").write_bytes(b"impact")
    initial = build()
    (stadiums / "night.png").write_bytes(b"new night")
    stadium = build()
    (stadiums / "impact.png").write_bytes(b"new impact")
    impact = build()
    (themes / "clubs.json").write_bytes(b'{"club": "new colours"}')
    assert len({initial, stadium, impact, build()}) == 4


def test_stages_and_explicit_finality(runner, match):
    svc, clock = runner
    kickoff = instant(match["kickoff_time"])
    for offset, state in [(1440, "planned"), (359, "draft"), (180, "review"), (60, "review")]:
        clock[0] = kickoff - minutes(offset)
        (jid,) = svc.plan([match], clock[0])
        assert svc.job(jid)["state"] == state
        assert svc.plan([match], clock[0]) == [jid]
    assert svc.db.execute("SELECT count(*) FROM versions").fetchone()[0] == 3
    assert not svc.plan([match], kickoff + minutes(122))
    assert svc.job(jid)["state"] == "expired"
    assert svc.db.execute("SELECT count(*) FROM checkpoints").fetchone()[0] == 1
    svc.plan([{**match, "status": "finished"}], kickoff + minutes(135))
    assert svc.db.execute("SELECT count(*) FROM checkpoints").fetchone()[0] == 2


def test_grouping_priority_bounded_and_stable(match):
    kickoff = instant(match["kickoff_time"])
    now = kickoff - minutes(180)
    rows = [
        dict(match, fixture=n, kickoff_time=utc(kickoff + minutes(delay)))
        for n, delay in enumerate([0, 0, 0, 0, 0, 25, 50, 60], 1)
    ]
    assert [len(g) for g in Matchday.groups(rows[::-1], now, Policy())] == [5, 1, 1, 1]
    rule = Policy(standalone=(3,), excluded=(1,), priority=(8,), group_minutes=30)
    groups = Matchday.groups(rows[::-1], now, rule)
    assert [[m["fixture"] for m in g] for g in groups] == [[7, 8], [2, 4, 5, 6], [3]]
    assert Matchday.groups([], now, rule) == []
    assert [len(g) for g in Matchday.groups(rows, now, Policy(max_album=3))] == [3, 2, 1, 1, 1]
    assert len(Matchday.groups([match, dict(match, fixture=999, gw=18)], now, rule)) == 2


def test_album_receipt_reserves_constituents_and_double_gw(runner):
    svc, clock = runner
    matches = [m for m in demo.sample() if m["fixture"] in (164, 165, 167, 170)]
    # Simulate a fifth same-time fixture for the album contract.
    extra = next(m for m in demo.sample() if m["fixture"] == 169)
    extra["kickoff_time"] = matches[0]["kickoff_time"]
    matches.append(extra)
    matches.sort(key=lambda m: m["fixture"])
    clock[0] = instant(matches[0]["kickoff_time"]) - minutes(165)
    jid = prepare(runner, matches)
    p = MockPublisher()
    p.publish = Mock(wraps=p.publish)
    assert svc.send(jid, matches, p, clock[0])
    assert len(next(iter(p.posts.values()))["photo_ids"]) == 6
    images, caption, (cover, *tiles) = p.publish.call_args.args
    assert captions.validate(caption, matches, layout="poster")
    assert all(m[side]["name"] in cover for m in matches for side in ("home", "away"))
    assert tiles == [captions.poster_alt(m) for m in matches]
    with pytest.raises(ValueError):
        Matchday.describe(matches, len(matches), layout="poster")
    for image in images:
        with Image.open(io.BytesIO(image)) as im:
            assert im.size == (1080, 1080)
    assert svc.plan(matches[:-1], clock[0]) == []
    assert all(svc.held(m) for m in matches)
    assert not svc.held(dict(matches[0], fixture=998))
    assert not svc.held(dict(matches[0], season="2027-28"))
    assert not svc.capacity(clock[0] + minutes(59))
    assert svc.capacity(clock[0] + minutes(60))


@pytest.mark.parametrize("status", ["postponed", "cancelled", "finished", "started"])
def test_off_calendar_never_sends(runner, match, status):
    svc, clock = runner
    jid = prepare(runner, [match])
    assert svc.plan([dict(match, status=status, kickoff_time=None)], clock[0]) == []
    assert svc.job(jid)["state"] == "superseded"
    assert not svc.send(jid, [match], MockPublisher(), clock[0])
    assert svc.plan([match], clock[0]) == [jid]
    assert svc.job(jid)["state"] == "review"


def test_time_change_replaces_approval_and_resets_override(runner, match):
    svc, clock = runner
    jid = prepare(runner, [match], False)
    j = svc.job(jid)
    with pytest.raises(Conflict, match="late"):
        svc.action(dict(job=jid, version=j["version"], action="approve"))
    svc.action(
        dict(job=jid, version=j["version"], action="reschedule", due=utc(clock[0] + minutes(5)))
    )
    svc.action(dict(job=jid, version=svc.job(jid)["version"], action="approve"))
    moved = dict(match, kickoff_time=utc(instant(j["kickoff"]) + minutes(30)))
    assert svc.plan([moved], clock[0]) == [jid]
    new = svc.job(jid)
    assert not new["override_due"] and new["state"] == "review"
    assert instant(new["due"]) == clock[0] + minutes(30)
    assert not svc.send(jid, [moved], MockPublisher(), instant(new["due"]))


def test_stale_facts_manual_edits_and_identity_change(runner, match):
    svc, clock = runner
    jid = prepare(runner, [match])
    j = svc.job(jid)
    original = svc.version(j)
    with pytest.raises(ValueError, match="unsupported"):
        svc.action(dict(job=jid, version=j["version"], action="edit", caption="100 goals"))
    assert svc.job(jid)["version"] == original["id"]
    changed = deepcopy(match)
    changed["home"]["goals"] += 0.1
    assert not svc.send(jid, [changed], MockPublisher(), clock[0])
    assert not svc.send(jid, [dict(match, blocks=["missing_goals"])], MockPublisher(), clock[0])
    svc.plan([changed], clock[0])
    assert svc.job(jid)["state"] == "review" and svc.job(jid)["version"] != j["version"]
    with pytest.raises(Conflict):
        svc.action(dict(job=jid, version=j["version"], action="approve"))
    svc.plan([dict(match, blocks=["forecast_stale"])], clock[0])
    assert svc.job(jid)["state"] == "blocked"
    assert not svc.version(svc.job(jid))["caption"]


def test_studio_excludes_one_and_regroups(runner):
    svc, clock = runner
    group = sorted(
        [m for m in demo.sample() if m["fixture"] in (164, 165)], key=lambda m: m["fixture"]
    )
    clock[0] = instant(group[0]["kickoff_time"]) - minutes(165)
    jid = prepare(runner, group)
    svc.action(dict(job=jid, version=svc.job(jid)["version"], action="exclude", fixture=164))
    (remaining,) = svc.plan(group, clock[0])
    assert remaining != jid and [
        m["fixture"] for m in json.loads(svc.job(remaining)["fixtures"])
    ] == [165]


def test_competing_publishers_one_winner(runner, match):
    svc, clock = runner
    jid = prepare(runner, [match])
    barrier = Barrier(2)
    p = MockPublisher()

    def send(_):
        with closing(connect(svc.cfg.directory)) as db:
            other = Delivery(db, svc.cfg, svc.clock)
            barrier.wait(timeout=10)
            return other.send(jid, [match], p, clock[0])

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(send, [0, 1])) == [False, True]
    assert len(p.posts) == 1
    assert svc.db.execute("SELECT count(*) FROM attempts").fetchone()[0] == 1
    assert not svc.send(jid, [match], p, clock[0])


def test_crash_ambiguous_blocks_reopen_and_resend(runner, match):
    svc, clock = runner
    jid = prepare(runner, [match])
    j = svc.job(jid)
    assert svc.claim(jid, j["version"], [])
    clock[0] += minutes(11)
    svc.plan([match], clock[0])
    assert svc.job(jid)["state"] == "uncertain"
    assert svc.held(match) and not svc.capacity(clock[0])
    with pytest.raises(Conflict):
        svc.action(dict(job=jid, version=j["version"], action="reopen"))


def test_confirmed_failure_can_be_reopened_with_fresh_review(runner, match):
    svc, clock = runner
    jid = prepare(runner, [match])
    p = MockPublisher(fail="permission")
    assert not svc.send(jid, [match], p, clock[0])
    j = svc.job(jid)
    assert j["state"] == "failed" and not svc.held(match)
    svc.action(dict(job=jid, version=j["version"], action="reopen"))
    assert svc.job(jid)["state"] == "blocked"
    svc.plan([match], clock[0])
    j = svc.job(jid)
    assert j["state"] == "review" and not svc.send(jid, [match], p, clock[0])
    svc.action(
        dict(job=jid, version=j["version"], action="reschedule", due=utc(clock[0] + minutes(10)))
    )
    svc.action(dict(job=jid, version=svc.job(jid)["version"], action="approve"))
    clock[0] += minutes(10)
    assert svc.send(jid, [match], p, clock[0])


def test_approved_then_cutoff_or_stop(runner, match):
    svc, clock = runner
    jid = prepare(runner, [match])
    p = MockPublisher()
    svc.action({"action": "pause"})
    assert not svc.send(jid, [match], p, clock[0])
    svc.action({"action": "resume"})
    clock[0] = instant(match["kickoff_time"]) + minutes(1)
    assert not svc.send(jid, [match], p, clock[0])
    assert not p.posts


def test_automatic_and_final_data_expiry(runner, match):
    svc, clock = runner
    cfg = svc.cfg.model_copy(update={"policy": svc.p.model_copy(update={"mode": "FULL_AUTO"})})
    svc = Delivery(svc.db, cfg, svc.clock)
    jid = prepare((svc, clock), [match], False)
    assert svc.allowed(svc.job(jid), clock[0])
    p = MockPublisher()
    assert not svc.send(jid, [match], p, clock[0] - minutes(4))
    assert not p.posts
    assert not svc.current(dict(match, official_at=utc(clock[0] + minutes(1))), clock[0])
    assert not svc.current(dict(match, as_of=utc(clock[0] - minutes(10081))), clock[0])


def test_simulated_recovery_results():
    results = demo.simulate()
    assert [r["scenario"] for r in results] == ["success", "ambiguous", "retryable"]
    assert all(r["simulated"] and len(r["cohorts"]) for r in results)
    assert results[1]["post"]["reconciled"]
    assert "retry" in [e["kind"] for e in results[2]["events"]]


@pytest.mark.parametrize("layout", ["poster", "single"])
def test_approved_selection_removed_on_injury(runner, match, layout):
    svc, clock = runner
    (jid,) = svc.plan([match], clock[0])
    j = svc.job(jid)
    opts = json.loads(j["options"])
    opts["layout"] = layout
    player = match["away"]["players"][0]
    opts["players"] = {"168-away": player["code"]}
    svc.action({"job": jid, "version": j["version"], "action": "regenerate", "options": opts})
    version = svc.version(svc.job(jid))
    if layout == "poster":
        assert json.loads(version["facts"])[0]["away"]["poster_player_code"] == player["code"]
    else:
        assert player["name"] in version["caption"]
    svc.action({"job": jid, "version": svc.job(jid)["version"], "action": "approve"})
    fresh = deepcopy(match)
    for key in ["players", "candidates"]:
        fresh["away"][key] = [p for p in fresh["away"][key] if p["code"] != player["code"]]
    svc.plan([fresh], clock[0] + minutes(10))
    revised = svc.job(jid)
    assert revised["state"] == "review" and revised["edited"]
    assert json.loads(revised["options"])["layout"] == layout
    assert json.loads(revised["options"])["players"] == {}
    assert "poster_player_code" not in json.loads(svc.version(revised)["facts"])[0]["away"]
    assert player["name"] not in svc.version(revised)["caption"]
    assert not svc.allowed(revised, instant(j["due"]))


def test_capture_heartbeat_preserves_evidence_and_approval(runner, match):
    svc, clock = runner
    jid = prepare(runner, [match])
    original = svc.job(jid)
    new = dict(match, official_at=utc(clock[0]))
    new["provenance"] = {**match["provenance"], "official_at": new["official_at"]}
    svc.plan([new], clock[0])
    current = svc.job(jid)
    assert current["state"] == "approved" and original["version"] == current["version"]
    assert json.loads(svc.version(current)["facts"])[0]["official_at"] == match["official_at"]
    assert json.loads(current["fixtures"])[0]["official_at"] == new["official_at"]
    assert svc.send(jid, [new], MockPublisher(), clock[0])
    proof = svc.db.execute("SELECT evidence FROM attempts").fetchone()
    assert json.loads(proof[0])[0]["official_at"] == new["official_at"]


def test_auto_mode_and_damaged_png(runner, match):
    svc, clock = runner
    cfg = svc.cfg.model_copy(update={"policy": svc.p.model_copy(update={"mode": "FULL_AUTO"})})
    svc = Delivery(svc.db, cfg, svc.clock)
    jid = prepare((svc, clock), [match], False)
    publisher = MockPublisher()
    with svc.db:
        svc.db.execute("UPDATE png SET data=?", (b"corrupt",))
    with pytest.raises(ValueError, match="damaged"):
        svc.send(jid, [match], publisher, clock[0])
    assert not publisher.posts and not svc.held(match)


def test_auto_mode_once_and_daily_limit(runner, match):
    svc, clock = runner
    cfg = svc.cfg.model_copy(
        update={"policy": svc.p.model_copy(update={"mode": "FULL_AUTO", "max_per_day": 1})}
    )
    svc = Delivery(svc.db, cfg, svc.clock)
    jid = prepare((svc, clock), [match], False)
    publisher = MockPublisher()
    assert svc.send(jid, [match], publisher, clock[0])
    assert not svc.capacity(clock[0] + minutes(61))
    assert svc.capacity(clock[0] + minutes(151))
    assert not svc.send(jid, [match], publisher, clock[0])
