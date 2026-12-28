"""Worker boundaries. No network, provider credentials, Page or real-time clock."""

import json
from contextlib import closing
from copy import deepcopy
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from comet_social import captions, demo, facts, sources, worker
from comet_social.config import Policy, Settings
from comet_social.delivery import Delivery
from comet_social.store import connect, migrate, setting


@pytest.fixture
def rig(tmp_path, monkeypatch):
    migrate(tmp_path)
    fixture = next(m for m in demo.sample() if m["fixture"] == 168)
    when = sources.instant(fixture["kickoff_time"]) - timedelta(hours=2)
    reads = []
    publisher = Mock()
    publish = Mock()
    gate = Mock(return_value=publisher)
    measure = Mock()
    fake = SimpleNamespace(
        now=when,
        match=fixture,
        reads=reads,
        gate=gate,
        publish=publish,
        measure=measure,
        root=tmp_path,
    )

    def feed():
        revision = len(reads) + 1
        m = deepcopy(fake.match)
        m["official_at"] = sources.utc(fake.now)
        m["provenance"] = {"generation": revision, "offline": False}
        data = {"offline": False, "rows": [m]}
        reads.append(data)
        return data

    fake.feed = feed

    def normalize(data, now, policy):
        assert now == fake.now and policy["max_availability_minutes"] == 90
        return data["rows"]

    def delivery(db, cfg):
        svc = Delivery(db, cfg, clock=lambda: fake.now)
        svc.live = gate
        # Only observe the handoff to the delivery boundary. No Page adapter is built.
        svc.send = publish
        svc.measure = measure
        return svc

    def forbid_network(*args, **kwargs):
        pytest.fail("worker test attempted network access")

    monkeypatch.setattr(worker, "Delivery", delivery)
    monkeypatch.setattr(worker.sources, "load_public", feed)
    monkeypatch.setattr(facts, "matches", normalize)
    monkeypatch.setattr(httpx.Client, "send", forbid_network)
    monkeypatch.setenv("OPENAI_API_KEY", "offline-test")
    monkeypatch.delenv("FACEBOOK_PAGE_ACCESS_TOKEN", raising=False)
    return fake


def config(rig, mode="FULL_AUTO", *, stop=False, enabled=True, ai_budget=0, layout="poster"):
    return Settings(
        directory=rig.root,
        page="test-only",
        policy=Policy(mode=mode, layout=layout),
        stop=stop,
        enabled=enabled,
        provider="openai" if ai_budget else "none",
        model="test-only",
        budget=ai_budget,
        input_rate=1,
        output_rate=5,
    )


@pytest.mark.parametrize(
    "mode,enabled,stop",
    [("DRY_RUN", True, False), ("FULL_AUTO", False, False), ("FULL_AUTO", True, True)],
)
def test_no_outbound_calls_with_any_delivery_lock(rig, mode, enabled, stop):
    # Keep an AI-eligible layout here so these tests exercise the delivery locks.
    cfg = config(rig, mode, enabled=enabled, stop=stop, ai_budget=1, layout="single")
    result = worker.tick(cfg)
    assert result == {"jobs": 1, "mode": mode, "paused": stop}
    assert len(rig.reads) == 1
    rig.gate.assert_not_called()
    rig.publish.assert_not_called()
    rig.measure.assert_not_called()
    with closing(connect(rig.root)) as db:
        assert setting(db, "last_tick") == sources.utc(rig.now)
        assert not setting(db, "last_error")
        assert db.execute("SELECT count(*) FROM ai").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM png").fetchone()[0] == 1
        assert db.execute("SELECT caption FROM versions").fetchone()[0]


def test_handoff_uses_second_read_and_no_earlier_snapshot(rig):
    result = worker.tick(config(rig))
    assert result["jobs"] == 1 and len(rig.reads) == 2
    rig.publish.assert_called_once()
    _, group, publisher, checked = rig.publish.call_args.args
    assert group[0]["provenance"]["generation"] == 2
    assert checked == rig.now and publisher is rig.gate.return_value
    rig.measure.assert_called_once_with(publisher)


def test_late_postponement_invalidates_queued_group(rig, monkeypatch):
    def feed():
        data = rig.feed()
        if len(rig.reads) == 2:
            data["rows"][0].update(status="postponed", kickoff_time=None)
        return data

    monkeypatch.setattr(worker.sources, "load_public", feed)
    worker.tick(config(rig))
    assert len(rig.reads) == 2
    rig.publish.assert_not_called()
    with closing(connect(rig.root)) as db:
        assert db.execute("SELECT state FROM jobs").fetchone()[0] == "superseded"


@pytest.mark.parametrize("attempt,marker", [(1, True), (1, None), (1, 0), (2, True), (2, None)])
def test_offline_and_missing_source_proof_block_delivery(rig, monkeypatch, attempt, marker):
    def untrusted():
        data = rig.feed()
        if len(rig.reads) == attempt:
            if marker is None:
                data.pop("offline")
            else:
                data["offline"] = marker
        return data

    monkeypatch.setattr(worker.sources, "load_public", untrusted)
    with pytest.raises(RuntimeError, match="Matchday tick blocked"):
        worker.tick(config(rig))
    assert len(rig.reads) == attempt
    rig.publish.assert_not_called()
    rig.measure.assert_not_called()
    with closing(connect(rig.root)) as db:
        assert setting(db, "last_error") == "ValueError"
        assert not setting(db, "last_tick")
        assert db.execute("SELECT count(*) FROM attempts").fetchone()[0] == 0


def test_source_exception_redacted_and_next_tick_recovers(rig, monkeypatch, caplog):
    def broken():
        raise ValueError("restricted-response-content")

    monkeypatch.setattr(worker.sources, "load_public", broken)
    cfg = config(rig, "DRY_RUN")
    with pytest.raises(RuntimeError) as error:
        worker.tick(cfg)
    assert "restricted-response-content" not in str(error.value) + caplog.text
    with closing(connect(rig.root)) as db:
        assert setting(db, "last_error") == "ValueError"
        assert db.execute("SELECT detail FROM events").fetchone()[0] == "tick_failed_ValueError"
    monkeypatch.setattr(worker.sources, "load_public", rig.feed)
    worker.tick(cfg)
    with closing(connect(rig.root)) as db:
        assert setting(db, "last_error") == ""
        assert setting(db, "last_tick") == sources.utc(rig.now)


def test_poster_never_reserves_ai_budget_or_contacts_provider(rig, monkeypatch):
    choose = Mock(side_effect=AssertionError("Unexpected provider"))
    monkeypatch.setattr(captions, "openai_selector", choose)
    result = worker.tick(config(rig, "REVIEW_REQUIRED", ai_budget=1))
    assert result["jobs"] == 1
    choose.assert_not_called()
    with closing(connect(rig.root)) as db:
        assert db.execute("SELECT count(*) FROM ai").fetchone()[0] == 0
        text = db.execute("SELECT caption FROM versions").fetchone()[0]
        assert "xGC" in text and "xP" not in text


def test_ai_reservation_reuse_failure_and_daily_limit(rig, monkeypatch):
    # At these rates one 16,384-input + 128-output reservation costs USD 0.017024.
    # A timeout keeps its reservation so a changed draft cannot exceed the daily cap.
    choose = Mock(side_effect=httpx.ReadTimeout("offline"))
    monkeypatch.setattr(captions, "openai_selector", lambda *args, **kwargs: choose)
    cfg = config(rig, "REVIEW_REQUIRED", ai_budget=0.02, layout="single")
    worker.tick(cfg)
    worker.tick(cfg)
    rig.match["home"]["goals"] += 0.25
    worker.tick(cfg)
    assert len(rig.reads) == 3
    choose.assert_called_once()
    rig.publish.assert_not_called()
    with closing(connect(rig.root)) as db:
        records = db.execute("SELECT * FROM ai").fetchall()
        assert len(records) == 1
        record = records[0]
        assert record["cost"] is None and record["reserve"] == pytest.approx(0.017024)
        assert json.loads(record["usage"])[0]["outcome"] == "fallback"
        assert db.execute("SELECT count(*) FROM versions").fetchone()[0] == 2
        assert db.execute("SELECT state FROM jobs").fetchone()[0] == "review"
